"""Exhibit: a read-only repository review agent.

The report goes to stdout so it can be redirected to a file; progress and
diagnostics go to stderr. Exit codes: 0 report produced, 1 error, 2 a finding
at the ``--fail-on`` severity or above.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .config import load_config
from .prompt_loader import TASKS
from .review import SEVERITIES, Finding, ReviewResult, run_task

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_GATE_FAILED = 2

_SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}


def _progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(
        prog="exhibit",
        description="只读审查一个仓库，输出 Markdown 报告与可校验的 findings。",
    )
    parser.add_argument(
        "--task",
        choices=TASKS,
        default="review_repo",
        help="审查类型（默认 review_repo）",
    )
    parser.add_argument("--repo-path", default=".", help="目标仓库路径")
    parser.add_argument("--commit-range", default="", help="git 审查的 commit range")
    parser.add_argument("--branch", default="", help="git 审查的基线分支")
    parser.add_argument("--model", default="", help="模型覆盖")
    parser.add_argument(
        "--json",
        dest="json_path",
        default="",
        metavar="PATH",
        help="把 findings 写成 JSON 文件",
    )
    parser.add_argument(
        "--fail-on",
        choices=SEVERITIES,
        default="",
        help="存在该严重度或更高的已验证问题时，以退出码 2 结束",
    )
    parser.add_argument(
        "--protocol",
        action="store_true",
        help=argparse.SUPPRESS,  # used by the TUI, not by humans
    )
    return parser


def worst_severity(findings: list[Finding]) -> str:
    """Return the highest severity among ``findings``, or "" when there are none."""
    if not findings:
        return ""
    return max(findings, key=lambda item: _SEVERITY_RANK[item.severity]).severity


def _write_json(
    path: str, task: str, params: dict[str, str], result: ReviewResult
) -> None:
    payload = {
        "task": task,
        "repo": params.get("repo_path", ""),
        "findings": [item.as_dict() for item in result.findings],
        "dropped": [item.as_dict() for item in result.dropped],
        "truncated": result.truncated,
    }
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _progress(f"findings 已写入 {target}")


def main(argv: list[str] | None = None) -> int:
    """Run one review and return the process exit code."""
    # A redirected pipe defaults to the locale codec (GBK on Windows), which
    # would corrupt any character outside it. Reports are UTF-8. Captured or
    # wrapped streams may not expose `reconfigure`, so only use it when present.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.protocol:
        from .serve import serve

        return serve(str(Path(args.repo_path).resolve()))
    params = {
        "repo_path": args.repo_path,
        "commit_range": args.commit_range,
        "branch": args.branch,
        "model": args.model,
    }

    try:
        config = load_config()
        result = asyncio.run(
            run_task(args.task, params, config, on_status=_progress)
        )
    except Exception as exc:  # noqa: BLE001 - the CLI is the error boundary
        _progress(f"错误：{type(exc).__name__}: {exc}")
        return EXIT_ERROR

    print(result.report)
    if result.dropped:
        _progress(
            f"已丢弃 {len(result.dropped)} 条引用不存在的问题："
            + ", ".join(f"{item.file}:{item.line}" for item in result.dropped[:5])
        )
    if args.json_path:
        _write_json(args.json_path, args.task, params, result)

    if args.fail_on:
        worst = worst_severity(result.findings)
        if worst and _SEVERITY_RANK[worst] >= _SEVERITY_RANK[args.fail_on]:
            _progress(f"质量门禁未通过：存在 {worst} 严重度问题")
            return EXIT_GATE_FAILED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
