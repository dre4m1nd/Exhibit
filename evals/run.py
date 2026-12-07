"""Score review reports against the labelled defect sets.

Usage (from the repository root)::

    python -m evals.run                      # score every report in evals/reports
    python -m evals.run --case fixture-repo  # score one case
    python -m evals.run --run --case fixture-repo
                                             # generate the report first (needs a key)

``--run`` calls the real model. The default mode only reads saved reports, so it
is safe in CI.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .matcher import Case, load_case, load_cases, parse_citations, score

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent
CASES_DIR = EVALS_DIR / "cases"
REPORTS_DIR = EVALS_DIR / "reports"


def _find_case(name_or_path: str) -> Path:
    candidate = Path(name_or_path)
    if candidate.is_file():
        return candidate
    path = CASES_DIR / f"{name_or_path}.json"
    if not path.is_file():
        raise FileNotFoundError(f"no case named {name_or_path!r} in {CASES_DIR}")
    return path


def _report_path(case: Case) -> Path:
    return REPORTS_DIR / f"{case.name}.md"


async def _generate(case: Case) -> str:
    """Run the review with the real model and return its markdown."""
    from agent.config import load_config
    from agent.review import run_review
    from agent.sandbox import Sandbox

    repo = REPO_ROOT / case.repo
    report, _truncated = await run_review(
        case.task,
        load_config(),
        {"repo_path": str(repo)},
        sandbox=Sandbox.create(repo),
    )
    return report


def _score_case(case: Case, markdown: str, tolerance: int) -> dict:
    citations = parse_citations(markdown)
    return {
        "case": case.name,
        "repo": case.repo,
        "task": case.task,
        **score(citations, case.defects, tolerance),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.run")
    parser.add_argument("--case", help="Case name or path (default: all cases)")
    parser.add_argument("--report", help="Score this report file instead")
    parser.add_argument(
        "--run",
        action="store_true",
        help="Generate the report with the real model before scoring",
    )
    parser.add_argument("--tolerance", type=int, default=3)
    parser.add_argument("--json", action="store_true", help="Emit JSON only")
    args = parser.parse_args(argv)

    cases = (
        [load_case(_find_case(args.case))]
        if args.case
        else load_cases(CASES_DIR)
    )
    if not cases:
        print(f"no cases found in {CASES_DIR}", file=sys.stderr)
        return 1

    results: list[dict] = []
    for case in cases:
        if args.run:
            markdown = asyncio.run(_generate(case))
            REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            _report_path(case).write_text(markdown, encoding="utf-8")
        else:
            report = Path(args.report) if args.report else _report_path(case)
            if not report.is_file():
                print(f"skip {case.name}: no report at {report}", file=sys.stderr)
                continue
            markdown = report.read_text(encoding="utf-8")
        results.append(_score_case(case, markdown, args.tolerance))

    if not results:
        print("nothing to score", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    header = f"{'case':<20}{'recall':>8}{'precision':>11}{'defects':>9}{'cites':>7}"
    print(header)
    print("-" * len(header))
    for item in results:
        print(
            f"{item['case']:<20}{item['recall']:>8.3f}{item['precision']:>11.3f}"
            f"{item['defects']:>9}{item['citations']:>7}"
        )
        for missed in item["missed"]:
            print(f"    missed {missed['path']}:{missed['line']}  {missed['why']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
