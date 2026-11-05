# -*- coding: utf-8 -*-
"""Fixture application entrypoint."""

from __future__ import annotations

from core.report import Report
from adapters.reader import iter_source_files, read_text


def build_report(root: str = ".") -> Report:
    """Scan ``root`` and produce a summary report."""
    report = Report(title="Fixture Scan")
    files = iter_source_files(__import__("pathlib").Path(root))
    for path in files:
        body = read_text(path)
        if not body.strip():
            report.add("低", str(path), "文件为空")
    return report


if __name__ == "__main__":
    print(build_report().to_markdown())
