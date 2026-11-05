# -*- coding: utf-8 -*-
"""Reads source files for the fixture project."""

from __future__ import annotations

from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}


def iter_source_files(root: Path) -> list[Path]:
    """Return every non-ignored file under ``root``."""
    found: list[Path] = []
    stack = [root]
    while stack:
        current = stack.pop()
        if any(part in SKIP_DIRS for part in current.parts):
            continue
        if current.is_file():
            found.append(current)
            continue
        stack.extend(sorted(current.iterdir()))
    return found


def read_text(path: Path, limit: int = 4000) -> str:
    """Read a text file, returning an empty string on failure."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""
