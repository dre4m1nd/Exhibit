"""The workspace sandbox: one enforcement point for paths and subprocesses.

Every filesystem tool and every git invocation goes through :class:`Sandbox`.
Before this module the same rules lived in three copies (``fs._resolve_inside``,
``git._repo_dir``, ``permissions._resolve``), the root came from a process-global
environment variable, and ``git_diff`` mutated the user's index to make
untracked files visible. One object, one set of rules, no writes.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .errors import ToolFailure, out_of_sandbox

#: Noise directories excluded from listings, walks, and the survey census.
IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".idea",
    ".vscode",
}

#: Directories excluded from listings and walks. Write protection is the
#: editor's job (see ``permissions.py``), which keeps its own list so that
#: legitimate build output directories stay writable.

#: git subcommands a tool may run; anything else is refused.
GIT_SUBCOMMANDS = frozenset({"status", "diff", "log", "show", "rev-parse"})

GIT_TIMEOUT = 60

#: Environment passed to git. The agent's own variables (GIT_DIR, proxy
#: settings, credentials) must not decide what a review sees.
GIT_ENV_KEEP = frozenset(
    {
        "PATH",
        "HOME",
        "USERPROFILE",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "COMSPEC",
        "PATHEXT",
        "TEMP",
        "TMP",
        "LANG",
        "LC_ALL",
    }
)


@dataclass(frozen=True)
class CommandResult:
    """The outcome of one sandboxed subprocess call."""

    args: tuple[str, ...]
    ok: bool
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    timed_out: bool = False

    @property
    def output(self) -> str:
        return self.stdout.strip()

    @property
    def error(self) -> str:
        detail = self.stderr.strip() or self.stdout.strip() or "未知错误"
        return f"git {' '.join(self.args)} 失败：{detail}"


def _inside(root: Path, candidate: Path) -> bool:
    return candidate == root or root in candidate.parents


@dataclass(frozen=True)
class Sandbox:
    """The workspace every tool is confined to.

    Args:
        root: Absolute directory tools may read and (after approval) write.
    """

    root: Path

    @classmethod
    def create(cls, path: str | Path) -> Sandbox:
        """Build a sandbox rooted at ``path``, resolved to an absolute path."""
        return cls(Path(path).expanduser().resolve())

    def resolve(self, path: str) -> Path:
        """Resolve ``path`` inside the sandbox, refusing to escape it.

        Relative paths are tried against the sandbox root first, then against
        the process working directory: models routinely echo back the
        caller-relative path they were shown.
        """
        candidate = Path(path)
        if candidate.is_absolute():
            resolved = candidate.resolve()
            if not _inside(self.root, resolved):
                raise out_of_sandbox(
                    f"路径越界（仅允许访问仓库内部）：{path}",
                    "改用相对仓库根目录的路径",
                )
            return resolved

        direct = (self.root / candidate).resolve()
        if direct.exists() and _inside(self.root, direct):
            return direct
        from_cwd = (Path.cwd() / candidate).resolve()
        if _inside(self.root, from_cwd):
            return from_cwd
        resolved = (self.root / candidate).resolve()
        if not _inside(self.root, resolved):
            raise out_of_sandbox(
                f"路径越界（仅允许访问仓库内部）：{path}",
                "改用相对仓库根目录的路径",
            )
        return resolved

    def resolve_safe(self, path: str) -> Path | None:
        """Resolve ``path`` inside the sandbox, or None when it escapes."""
        try:
            return self.resolve(path)
        except ToolFailure:
            return None

    def relative(self, path: Path | str) -> str:
        """Return a sandbox-relative POSIX path for reports and citations."""
        target = Path(path)
        try:
            return target.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return target.name

    def is_ignored(self, path: Path) -> bool:
        """Whether ``path`` sits below a noise directory.

        Only the part below the root is matched: a checkout inside ``.../build/``
        must not look like an empty repository.
        """
        try:
            parts = path.relative_to(self.root).parts
        except ValueError:
            return False
        return any(part in IGNORED_DIRS for part in parts)

    def walk(self, limit: int = 20_000) -> Iterator[Path]:
        """Yield non-ignored files under the root, bounded by ``limit``."""
        stack = [self.root]
        seen = 0
        while stack and seen < limit:
            current = stack.pop()
            if self.is_ignored(current):
                continue
            if current.is_file():
                seen += 1
                yield current
                continue
            try:
                children = sorted(current.iterdir())
            except OSError:
                continue
            stack.extend(children)

    def git_env(self) -> dict[str, str]:
        """A minimal environment for git, stripped of the agent's own state."""
        env = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in GIT_ENV_KEEP
        }
        # Never prompt, never touch the index as a side effect of reading.
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_OPTIONAL_LOCKS"] = "0"
        env["GIT_PAGER"] = "cat"
        env["GIT_CONFIG_PARAMETERS"] = "'core.quotepath=false'"
        return env

    def run_git(self, args: list[str], timeout: float = GIT_TIMEOUT) -> CommandResult:
        """Run one read-only git command inside the sandbox."""
        if not args or args[0] not in GIT_SUBCOMMANDS:
            allowed = ", ".join(sorted(GIT_SUBCOMMANDS))
            raise ToolFailure(
                "invalid_argument",
                f"不允许的 git 子命令：{args[0] if args else '(空)'}",
                f"仅支持 {allowed}",
            )
        try:
            completed = subprocess.run(  # noqa: S603 - argv, no shell
                ["git", "--no-optional-locks", *args],
                cwd=str(self.root),
                # Never inherit the agent's protocol stdin: a git child that
                # holds the pipe blocks the chat loop's reader thread.
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                env=self.git_env(),
            )
        except FileNotFoundError as exc:
            raise ToolFailure(
                "tool_error",
                "找不到 git 可执行文件，请先安装 Git",
                "安装 Git 后重试",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise ToolFailure(
                "tool_error",
                f"git {' '.join(args)} 执行超时（{timeout:g}s）",
                "缩小审查范围后重试",
            ) from exc
        except OSError as exc:
            raise ToolFailure(
                "tool_error",
                f"git 无法执行：{exc}",
                "检查仓库路径",
            ) from exc
        return CommandResult(
            args=tuple(args),
            ok=completed.returncode == 0,
            stdout=completed.stdout,
            stderr=completed.stderr,
            returncode=completed.returncode,
        )


__all__ = [
    "CommandResult",
    "GIT_SUBCOMMANDS",
    "IGNORED_DIRS",
    "Sandbox",
]
