"""Filesystem tools for Exhibit: listing, reading and searching files.

Every tool is bound to one :class:`~agent.sandbox.Sandbox` at build
time, so the model never supplies a repository path and no tool reads process
state. Failures raise :class:`~agent.errors.ToolFailure`, which reaches
the model as a JSON envelope with a code and a retry hint.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path

from agentscope.tool import FunctionTool

from ..errors import ToolFailure, guarded, not_found
from ..sandbox import IGNORED_DIRS, Sandbox

MAX_FILE_BYTES = 256 * 1024
MAX_TREE_ENTRIES = 80
MAX_READ_LINES = 400
MAX_MATCHES = 200
MAX_TREE_DEPTH = 3


def _looks_binary(path: Path) -> bool:
    """Detect binary files by NUL bytes in the first chunk."""
    try:
        with path.open("rb") as handle:
            return b"\x00" in handle.read(2048)
    except OSError:
        return True


def _sort_key(path: Path) -> tuple[int, str]:
    """Directories first, then case-insensitive name order."""
    return (0 if path.is_dir() else 1, path.name.lower())


def _tree(sandbox: Sandbox, root: Path, max_depth: int) -> tuple[list[str], bool]:
    """Render one directory tree, ignoring noise directories."""
    lines: list[str] = []
    truncated = False

    def walk(current: Path, depth: int) -> None:
        nonlocal truncated
        if depth > max_depth:
            return
        try:
            children = sorted(current.iterdir(), key=_sort_key)
        except OSError:
            return
        for child in children:
            if len(lines) >= MAX_TREE_ENTRIES:
                truncated = True
                return
            if sandbox.is_ignored(child):
                continue
            relative = sandbox.relative(child)
            if child.is_dir():
                lines.append(f"{relative}/")
                walk(child, depth + 1)
            else:
                lines.append(relative)

    walk(root, 1)
    return lines, truncated


def list_dir(sandbox: Sandbox, path: str = ".", max_depth: int = 3) -> str:
    """列出目录结构，自动忽略 .git、node_modules、.venv、__pycache__ 等噪音目录。

    Args:
        path: 仓库内的目录路径，相对仓库根目录或绝对路径。
        max_depth: 递归深度，默认 3。
    """
    root = sandbox.resolve(path)
    if not root.exists():
        raise not_found(
            f"目录不存在：{path}",
            "先用 list_dir('.') 查看根目录",
        )
    if not root.is_dir():
        raise ToolFailure(
            "not_a_directory",
            f"{path} 是文件而非目录",
            "改用 read_file 读取文件内容",
        )
    depth = max(1, min(int(max_depth), MAX_TREE_DEPTH))
    lines, truncated = _tree(sandbox, root, depth)
    body = "\n".join(lines) if lines else "（空目录）"
    footer = f"\n…（超过 {MAX_TREE_ENTRIES} 项，已省略）" if truncated else ""
    return f"目录 {root}：\n{body}{footer}"


def read_file(
    sandbox: Sandbox,
    path: str = ".",
    offset: int = 1,
    limit: int = 120,
) -> str:
    """读取文本文件内容，自动跳过二进制文件并限制行数。

    Args:
        path: 仓库内的文件路径，相对仓库根目录或绝对路径。
        offset: 起始行号，从 1 开始。
        limit: 最多返回的行数，默认 120，上限 400。
    """
    target = sandbox.resolve(path)
    if not target.exists():
        raise not_found(
            f"文件不存在：{path}",
            "先用 list_dir 或 grep_files 定位文件",
        )
    if not target.is_file():
        raise ToolFailure(
            "not_a_file",
            f"{path} 是目录而非文件",
            "改用 list_dir 查看目录结构",
        )
    if _looks_binary(target):
        return f"跳过：{path} 是二进制文件"

    limit = max(1, min(int(limit), MAX_READ_LINES))
    offset = max(1, int(offset))
    try:
        size = target.stat().st_size
        with target.open("r", encoding="utf-8", errors="replace") as handle:
            lines: list[str] = []
            for index, line in enumerate(handle, start=1):
                if index < offset:
                    continue
                if len(lines) >= limit:
                    break
                lines.append(f"{index}\t{line.rstrip()}")
    except OSError as exc:
        raise ToolFailure("tool_error", f"读取失败 {path}: {exc}", "稍后重试") from exc

    if not lines:
        return f"（{path} 在 offset={offset} 之后没有内容）"
    header = f"文件 {target}"
    if size > MAX_FILE_BYTES:
        header += f"（文件 {size} 字节，仅返回请求的行范围）"
    return f"{header}：\n" + "\n".join(lines)


def _iter_files(sandbox: Sandbox) -> Iterator[Path]:
    """Yield every non-ignored file under the sandbox root."""
    yield from sandbox.walk()


def grep_files(
    sandbox: Sandbox,
    pattern: str,
    path: str = ".",
    head_limit: int = 50,
) -> str:
    """在仓库内用正则搜索文本，返回 `路径:行号: 内容` 列表。

    Args:
        pattern: Python 正则表达式。
        path: 搜索目录或单个文件，相对仓库根目录或绝对路径。
        head_limit: 最多返回的匹配条数，默认 50。
    """
    root = sandbox.resolve(path)
    if not root.exists():
        raise not_found(
            f"搜索路径不存在：{path}",
            "先用 list_dir 确认目录结构",
        )
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ToolFailure(
            "invalid_regex",
            f"正则表达式无效：{pattern}（{exc}）",
            "改用合法的 Python 正则表达式",
        ) from exc

    limit = max(1, min(int(head_limit), MAX_MATCHES))
    matches: list[str] = []
    targets = [root] if root.is_file() else _iter_files(sandbox)
    for file_path in targets:
        if len(matches) >= limit:
            break
        if not file_path.is_file() or sandbox.is_ignored(file_path):
            continue
        try:
            with file_path.open("r", encoding="utf-8", errors="replace") as handle:
                for line_no, line in enumerate(handle, start=1):
                    if regex.search(line):
                        relative = sandbox.relative(file_path)
                        matches.append(f"{relative}:{line_no}: {line.strip()}")
                        if len(matches) >= limit:
                            break
        except OSError:
            continue

    if not matches:
        return f"未找到匹配：{pattern}"
    return "匹配结果：\n" + "\n".join(matches)


def build_fs_tools(
    sandbox: Sandbox,
    on_read: Callable[[str], None] | None = None,
) -> list[FunctionTool]:
    """Build the filesystem tools as AgentScope function tools."""

    def list_dir_tool(path: str = ".", max_depth: int = 3) -> str:
        """列出目录结构，自动忽略 .git、node_modules、.venv、__pycache__ 等噪音目录。"""
        return list_dir(sandbox, path, max_depth=max_depth)

    def read_file_tool(path: str = ".", offset: int = 1, limit: int = 120) -> str:
        """读取文本文件内容，自动跳过二进制文件并限制行数。"""
        result = read_file(sandbox, path, offset=offset, limit=limit)
        if on_read is not None and not result.startswith("跳过："):
            on_read(sandbox.relative(sandbox.resolve(path)))
        return result

    def grep_files_tool(pattern: str, path: str = ".", head_limit: int = 50) -> str:
        """在仓库内用正则搜索文本，返回 `路径:行号: 内容` 列表。"""
        return grep_files(sandbox, pattern, head_limit=head_limit)

    return [
        FunctionTool(guarded(list_dir_tool), name="list_dir", is_read_only=True),
        FunctionTool(guarded(read_file_tool), name="read_file", is_read_only=True),
        FunctionTool(
            guarded(grep_files_tool), name="grep_files", is_read_only=True
        ),
    ]


__all__ = [
    "IGNORED_DIRS",
    "MAX_FILE_BYTES",
    "MAX_MATCHES",
    "MAX_READ_LINES",
    "MAX_TREE_ENTRIES",
    "build_fs_tools",
    "grep_files",
    "list_dir",
    "read_file",
]
