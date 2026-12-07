"""Git tools for Exhibit: status, diff, log and branch comparison.

All four tools are read-only. ``git_diff`` used to run ``git add -N`` and
``git rm --cached`` so untracked files showed up in the diff; that rewrote the
user's index and left intent-to-add markers behind when interrupted. Untracked
files are now rendered by :func:`untracked_patch` from their contents, so a
review can see a new file without touching git state at all.
"""

from __future__ import annotations

from dataclasses import dataclass

from agentscope.tool import FunctionTool

from ..errors import ToolFailure, guarded
from ..sandbox import Sandbox

MAX_DIFF_CHARS = 12_000
MAX_UNTRACKED_FILES = 40
MAX_UNTRACKED_CHARS = 4_000
GIT_TIMEOUT = 60

#: Only read-only diff flags. Anything else (e.g. `--output=`) can write files.
ALLOWED_DIFF_FLAGS = {"--cached", "--staged", "--stat"}


@dataclass(frozen=True)
class GitReviewScope:
    """Whether a git review has anything the model should inspect."""

    empty: bool
    message: str = ""
    untracked_only: bool = False
    files: tuple[str, ...] = ()
    untracked_files: tuple[str, ...] = ()
    reason: str = ""


def _diff_target_args(target: str) -> list[str]:
    """Split a diff target, rejecting flags that can write files."""
    tokens = target.split()
    for token in tokens:
        if token.startswith("-") and token not in ALLOWED_DIFF_FLAGS:
            raise ToolFailure(
                "invalid_argument",
                f"不支持的 diff 参数 {token}",
                "仅支持 --cached / --staged / --stat",
            )
    return tokens


def _truncate(output: str) -> str:
    if len(output) <= MAX_DIFF_CHARS:
        return output
    return (
        output[:MAX_DIFF_CHARS]
        + f"\n\n（输出超过 {MAX_DIFF_CHARS} 字符，已截断；请改用更小的范围）"
    )


def _run(sandbox: Sandbox, args: list[str]) -> str:
    """Run one read-only git command, raising a structured failure on error."""
    result = sandbox.run_git(args, timeout=GIT_TIMEOUT)
    if not result.ok:
        if "not a git repository" in result.error.lower():
            raise ToolFailure(
                "not_a_repo",
                result.error,
                "确认目标路径是 git 仓库，或改用整仓审查",
            )
        raise ToolFailure("git_failed", result.error, "检查仓库状态后重试")
    return result.output or "（无输出）"


def git_status(sandbox: Sandbox) -> str:
    """查看工作区状态：已暂存改动、未暂存改动与未跟踪文件。"""
    return _run(sandbox, ["status", "--short", "--branch"])


def _untracked_paths(sandbox: Sandbox) -> list[str]:
    """List untracked files without changing any git state."""
    status = _run(
        sandbox, ["status", "--porcelain=v1", "--untracked-files=normal"]
    )
    if status == "（无输出）":
        return []
    return [line[3:].strip() for line in status.splitlines() if line.startswith("??")]


def untracked_patch(sandbox: Sandbox, paths: list[str]) -> str:
    """Render untracked files as a unified patch, read from their contents.

    Deterministic code replaces the old index mutation: no ``git add -N``, so a
    review can never leave the user's index modified.
    """
    blocks: list[str] = []
    budget = MAX_UNTRACKED_CHARS
    for relative in paths[:MAX_UNTRACKED_FILES]:
        target = sandbox.resolve(relative)
        if not target.is_file() or sandbox.is_ignored(target):
            continue
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        body = "".join(f"+{line}\n" for line in content.splitlines())
        block = (
            f"diff --git a/{relative} b/{relative}\n"
            f"new file mode 100644\n"
            f"--- /dev/null\n"
            f"+++ b/{relative}\n"
            f"@@ -0,0 +1,{len(content.splitlines())} @@\n{body}"
        )
        if len(block) > budget:
            blocks.append(
                f"diff --git a/{relative} b/{relative}\n"
                f"new file mode 100644\n"
                f"（新文件 {len(content)} 字符，已省略内容；请用 read_file 查看）"
            )
            break
        blocks.append(block)
        budget -= len(block)
    if not blocks:
        return ""
    header = "## 未跟踪文件（新增，未纳入 git 暂存区）\n"
    return _truncate(header + "\n".join(blocks))


def inspect_git_review_scope(
    sandbox: Sandbox,
    *,
    commit_range: str = "",
    branch: str = "",
) -> GitReviewScope:
    """Check a review target before starting an expensive model run.

    The worktree case uses ``git status`` so staged changes and untracked files
    are distinguished. Commit ranges and branches use ``git diff --name-only``
    with the same target syntax as the existing review tools.
    """
    if commit_range:
        output = _run(sandbox, ["diff", "--name-only", commit_range, "--"])
        if output == "（无输出）":
            return GitReviewScope(
                empty=True,
                message=f"未检测到 `{commit_range}` 范围内的变更。",
            )
        return GitReviewScope(empty=False, message="")

    if branch:
        output = _run(sandbox, ["diff", "--name-only", branch, "--"])
        if output == "（无输出）":
            return GitReviewScope(
                empty=True,
                message=f"未检测到分支/基线 `{branch}` 的差异。",
            )
        return GitReviewScope(empty=False, message="")

    status = _run(
        sandbox, ["status", "--porcelain=v1", "--untracked-files=normal"]
    )
    if status == "（无输出）":
        return GitReviewScope(
            empty=True,
            message="未检测到工作区未提交改动。",
        )

    lines = [line for line in status.splitlines() if line.strip()]
    tracked = [line for line in lines if not line.startswith("??")]
    untracked = [line[3:].strip() for line in lines if line.startswith("??")]
    if tracked:
        # Tracked changes are visible to `git diff`, so the review can proceed
        # normally while still listing untracked additions for context.
        return GitReviewScope(
            empty=False,
            message="",
            untracked_files=tuple(untracked),
        )
    # Only untracked files exist. Mark them so the review can still run by
    # making their full content visible to `git diff`.
    return GitReviewScope(
        empty=False,
        message="仅检测到未跟踪文件；已纳入审查范围。",
        untracked_only=True,
        files=tuple(untracked),
        untracked_files=tuple(untracked),
        reason="untracked_only",
    )


def _split_diff_target(
    sandbox: Sandbox, tokens: list[str]
) -> tuple[list[str], list[str]]:
    """Split a diff target into revisions and paths.

    A revision must precede the flags and a path must follow ``--``; putting a
    path before the flags makes git read it as a revision and fail with
    ``fatal: bad revision``. Existence decides which it is.
    """
    revisions: list[str] = []
    paths: list[str] = []
    for token in tokens:
        if token.startswith("-"):
            continue
        if sandbox.resolve(token).exists():
            paths.append(token)
        else:
            revisions.append(token)
    return revisions, paths


def git_diff(sandbox: Sandbox, target: str = "") -> str:
    """查看 diff：工作区未提交改动，或接受文件路径、commit、`HEAD~2` 之类引用。

    Args:
        target: 可选的 diff 目标，例如文件名、`--cached`、`HEAD~1`。
    """
    tokens = _diff_target_args(target) if target else []
    flags = [token for token in tokens if token.startswith("-")]
    revisions, paths = _split_diff_target(sandbox, tokens)
    # `--stat --patch` emits the summary block and the patch in one run; the
    # `--` separator keeps a path from being read as a revision.
    args = [
        "diff",
        *revisions,
        *flags,
        "--stat",
        "--patch",
        "--",
        *paths,
    ]
    # Untracked files are only visible to `git diff` once they are
    # intent-to-add; their content is rendered instead of being staged, so the
    # index is never modified.
    untracked: list[str] = []
    if not flags and not revisions:
        untracked = _untracked_paths(sandbox)
        if paths:
            wanted = paths[0]
            untracked = [path for path in untracked if path == wanted]
    patch = _run(sandbox, args)
    if untracked:
        extra = untracked_patch(sandbox, untracked)
        if extra:
            patch = f"{patch}\n\n{extra}" if patch != "（无输出）" else extra
    return patch


def git_log(sandbox: Sandbox, max_count: int = 10) -> str:
    """查看最近的提交历史（哈希、作者、日期、标题）。

    Args:
        max_count: 返回的提交数量，上限 50。
    """
    count = max(1, min(int(max_count), 50))
    return _run(
        sandbox,
        [
            "log",
            f"--max-count={count}",
            "--date=short",
            "--pretty=format:%h %ad %an %s",
        ],
    )


def git_branch_diff(sandbox: Sandbox, base: str = "main", head: str = "") -> str:
    """对比两个分支的差异，用于审查某个分支相对基线的改动。

    Args:
        base: 基线分支或提交，默认 main。
        head: 目标分支或提交，默认为当前 HEAD。
    """
    for token in (base, head):
        if token and (token.startswith("-") or any(char.isspace() for char in token)):
            raise ToolFailure(
                "invalid_argument",
                "不支持的 diff 目标",
                "分支或提交引用不能以 - 开头或包含空格",
            )
    target = f"{base}..{head}" if head else base
    return _run(sandbox, ["diff", target, "--stat", "--patch"])


def build_git_tools(sandbox: Sandbox) -> list[FunctionTool]:
    """Build the git tools as AgentScope function tools."""

    def git_status_tool() -> str:
        """查看工作区状态：已暂存改动、未暂存改动与未跟踪文件。"""
        return git_status(sandbox)

    def git_diff_tool(target: str = "") -> str:
        """查看 diff：工作区未提交改动，或接受文件路径、commit、`HEAD~2` 之类引用。"""
        return git_diff(sandbox, target)

    def git_log_tool(max_count: int = 10) -> str:
        """查看最近的提交历史（哈希、作者、日期、标题）。"""
        return git_log(sandbox, max_count)

    def git_branch_diff_tool(base: str = "main", head: str = "") -> str:
        """对比两个分支的差异，用于审查某个分支相对基线的改动。"""
        return git_branch_diff(sandbox, base, head)

    return [
        FunctionTool(guarded(git_status_tool), name="git_status", is_read_only=True),
        FunctionTool(guarded(git_diff_tool), name="git_diff", is_read_only=True),
        FunctionTool(guarded(git_log_tool), name="git_log", is_read_only=True),
        FunctionTool(
            guarded(git_branch_diff_tool), name="git_branch_diff", is_read_only=True
        ),
    ]


__all__ = [
    "ALLOWED_DIFF_FLAGS",
    "GitReviewScope",
    "MAX_DIFF_CHARS",
    "build_git_tools",
    "git_branch_diff",
    "git_diff",
    "git_log",
    "git_status",
    "inspect_git_review_scope",
    "untracked_patch",
]
