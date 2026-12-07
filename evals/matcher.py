"""Match a review report's citations against a labelled defect set.

The point is recall, not eloquence: a review that finds the seeded defects is
useful even if it words them differently. Precision is reported too, because a
report that cites everything scores well on recall alone.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

#: ``path:line`` citations as required by ``agent/prompts/report_rules.md``.
CITATION_RE = re.compile(r"(?P<path>[A-Za-z0-9_./\\-]+\.[A-Za-z0-9]+):(?P<line>\d+)")

#: A finding may point at the line before or after the seeded defect.
DEFAULT_TOLERANCE = 3


@dataclass(frozen=True)
class Citation:
    """One ``path:line`` reference extracted from a report."""

    path: str
    line: int


@dataclass(frozen=True)
class Case:
    """One labelled repository and the defects a good review should find."""

    name: str
    repo: str
    task: str
    defects: tuple[dict, ...]
    notes: str = ""


def normalize_path(path: str) -> str:
    """Compare paths regardless of separator style or a leading ``./``."""
    cleaned = path.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def parse_citations(markdown: str) -> list[Citation]:
    """Extract unique ``path:line`` citations from a report."""
    seen: dict[tuple[str, int], Citation] = {}
    for match in CITATION_RE.finditer(markdown):
        citation = Citation(
            normalize_path(match.group("path")),
            int(match.group("line")),
        )
        seen.setdefault((citation.path, citation.line), citation)
    return list(seen.values())


def _matches(citation: Citation, defect: dict, tolerance: int) -> bool:
    return (
        citation.path == normalize_path(defect["path"])
        and abs(citation.line - int(defect["line"])) <= tolerance
    )


def score(
    citations: list[Citation],
    defects: tuple[dict, ...] | list[dict],
    tolerance: int = DEFAULT_TOLERANCE,
) -> dict:
    """Return recall over seeded defects and precision over cited lines."""
    hits = [
        any(_matches(citation, defect, tolerance) for citation in citations)
        for defect in defects
    ]
    used = {
        (citation.path, citation.line)
        for citation in citations
        for defect in defects
        if _matches(citation, defect, tolerance)
    }
    total = len(defects)
    return {
        "defects": total,
        "recall": round(sum(hits) / total, 3) if total else 0.0,
        "citations": len(citations),
        "precision": round(len(used) / len(citations), 3) if citations else 0.0,
        "missed": [
            {
                "path": defect["path"],
                "line": defect["line"],
                "why": defect.get("why", ""),
            }
            for defect, hit in zip(defects, hits, strict=True)
            if not hit
        ],
    }


def load_case(path: str | Path) -> Case:
    """Read and validate one case file."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("name", "repo", "task", "defects"):
        if key not in payload:
            raise ValueError(f"{path}: missing '{key}'")
    defects = tuple(payload["defects"])
    if not defects:
        raise ValueError(f"{path}: 'defects' must not be empty")
    for defect in defects:
        for key in ("path", "line", "why"):
            if key not in defect:
                raise ValueError(f"{path}: defect missing '{key}': {defect}")
    return Case(
        name=str(payload["name"]),
        repo=str(payload["repo"]),
        task=str(payload["task"]),
        defects=defects,
        notes=str(payload.get("notes", "")),
    )


def load_cases(directory: str | Path) -> list[Case]:
    """Load every ``*.json`` case in ``directory``, sorted by name."""
    return [
        load_case(path)
        for path in sorted(Path(directory).glob("*.json"))
    ]


def validate_case(case: Case, repo_root: str | Path) -> list[str]:
    """Return the problems that would make a case stale or unusable."""
    root = Path(repo_root) / case.repo
    problems: list[str] = []
    if not root.is_dir():
        return [f"repo not found: {root}"]
    for defect in case.defects:
        target = root / normalize_path(defect["path"])
        if not target.is_file():
            problems.append(f"missing file: {defect['path']}")
            continue
        lines = len(target.read_text(encoding="utf-8").splitlines())
        line = int(defect["line"])
        if not 1 <= line <= lines:
            problems.append(
                f"{defect['path']}:{line} is outside 1..{lines}"
            )
    return problems
