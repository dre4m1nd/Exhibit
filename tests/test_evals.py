"""Tests for the report-quality eval matcher and its shipped cases."""

from __future__ import annotations

from pathlib import Path

import pytest

from evals import matcher

REPO_ROOT = Path(__file__).parent.parent
CASES_DIR = REPO_ROOT / "evals" / "cases"


def test_parse_citations_normalizes_and_dedupes() -> None:
    markdown = (
        "见 `./src/app.py:13` 与 `src\\app.py:13`，还有 "
        "`src/core/report.py:33`。"
    )

    citations = matcher.parse_citations(markdown)

    assert [(item.path, item.line) for item in citations] == [
        ("src/app.py", 13),
        ("src/core/report.py", 33),
    ]


def test_score_uses_a_line_tolerance_and_reports_misses() -> None:
    defects = (
        {"path": "a.py", "line": 10, "why": "first"},
        {"path": "b.py", "line": 20, "why": "second"},
    )
    citations = [matcher.Citation("a.py", 12), matcher.Citation("c.py", 1)]

    result = matcher.score(citations, defects, tolerance=3)

    assert result["defects"] == 2
    assert result["recall"] == 0.5
    assert result["citations"] == 2
    assert result["precision"] == 0.5
    assert [item["path"] for item in result["missed"]] == ["b.py"]


def test_score_without_citations_is_zero() -> None:
    result = matcher.score([], ({"path": "a.py", "line": 1, "why": ""},))

    assert result["recall"] == 0.0
    assert result["precision"] == 0.0


@pytest.mark.parametrize(
    "case", matcher.load_cases(CASES_DIR), ids=lambda case: case.name
)
def test_shipped_case_labels_point_at_real_lines(case: matcher.Case) -> None:
    """A stale label is worse than no label, so guard paths and line numbers."""
    assert matcher.validate_case(case, REPO_ROOT) == []
