"""Run one review: deterministic pre-flight, model work, and findings.

The flow is intentionally small. Everything that can be decided without a model
is decided first: a git review with no diff never calls one, and every reported
finding is checked against the workspace before it is trusted.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .agent import build_agent
from .config import Config, cache_dir
from .prompt_loader import get_evidence_prompt, get_user_prompt
from .sandbox import Sandbox
from .streaming import TRUNCATION_NOTE, run_agent
from .tools.git import GitReviewScope, inspect_git_review_scope

#: Evidence digests above this size defeat the point of the two-phase run.
EVIDENCE_CHARS = 12_000

#: Tasks whose subject is the current diff, so a snapshot must not be reused.
NON_INCREMENTAL_TASKS = frozenset({"review_git"})

#: `file -> (mtime, size)` snapshots above this many files are not written.
MAX_SNAPSHOT_FILES = 20_000

SEVERITIES = ("high", "medium", "low")

_FINDINGS_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)
_SEVERITY_ALIASES = {
    "high": "high",
    "中": "medium",
    "medium": "medium",
    "高": "high",
    "low": "low",
    "低": "low",
    "critical": "high",
    "低严重度": "low",
    "中严重度": "medium",
    "高严重度": "high",
}


@dataclass(frozen=True)
class Finding:
    """One machine-checkable defect claim."""

    severity: str
    file: str
    line: int
    message: str

    def as_dict(self) -> dict[str, object]:
        return {
            "severity": self.severity,
            "file": self.file,
            "line": self.line,
            "message": self.message,
        }


@dataclass
class ReviewResult:
    """What one review produced."""

    report: str = ""
    findings: list[Finding] = field(default_factory=list)
    dropped: list[Finding] = field(default_factory=list)
    truncated: bool = False
    #: True when a deterministic report replaced the model (e.g. empty diff).
    empty: bool = False


# -- deterministic pre-flight ------------------------------------------------


def empty_git_review_report(scope: GitReviewScope) -> str:
    """Return a deterministic report when there is no tracked diff to review."""
    details = [scope.message]
    if scope.files:
        details.extend(f"- `{path}`" for path in scope.files[:20])
        if len(scope.files) > 20:
            details.append(f"- 其余 {len(scope.files) - 20} 个未跟踪文件未列出")
    return "\n".join(
        [
            "# Git 变更审查：未检测到变更",
            "",
            "## 变更概览",
            *details,
            "",
            "## 高严重度问题",
            "无。",
            "",
            "## 中严重度问题",
            "无。",
            "",
            "## 低严重度问题",
            "无。",
            "",
            "## 结论",
            "没有可审查的 tracked diff，未调用模型。",
        ]
    )


# -- findings ----------------------------------------------------------------


def parse_findings(markdown: str) -> list[Finding]:
    """Extract the machine-readable findings block from a report.

    The report contract asks for one fenced ``json`` block shaped as
    ``{"findings": [{"severity", "file", "line", "message"}]}``. A report
    without one still counts as a report; it just has no findings to gate on.
    """
    blocks = _FINDINGS_BLOCK.findall(markdown)
    if not blocks:
        return []
    try:
        payload = json.loads(blocks[-1])
    except json.JSONDecodeError:
        return []
    raw = payload.get("findings") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    findings: list[Finding] = []
    for item in raw:
        finding = _coerce_finding(item)
        if finding is not None:
            findings.append(finding)
    return findings


def _coerce_finding(item: object) -> Finding | None:
    if not isinstance(item, dict):
        return None
    file = str(item.get("file") or item.get("path") or "").strip()
    if not file:
        return None
    try:
        line = int(item.get("line") or 0)
    except (TypeError, ValueError):
        return None
    severity = _SEVERITY_ALIASES.get(
        str(item.get("severity") or "").strip().lower(), ""
    )
    if not severity or line < 1:
        return None
    return Finding(
        severity=severity,
        file=file.replace("\\", "/").lstrip("./"),
        line=line,
        message=str(item.get("message") or item.get("why") or "").strip(),
    )


def verify_findings(
    findings: list[Finding], sandbox: Sandbox
) -> tuple[list[Finding], list[Finding]]:
    """Split findings into those whose citation exists and those that do not.

    This is the one quality check that costs nothing: a finding pointing at a
    file that is not there, or a line past the end of the file, is dropped
    before it can reach a report or a CI gate.
    """
    verified: list[Finding] = []
    dropped: list[Finding] = []
    for finding in findings:
        target = sandbox.resolve_safe(finding.file)
        if target is None or not target.is_file():
            dropped.append(finding)
            continue
        try:
            length = len(
                target.read_text(encoding="utf-8", errors="replace").splitlines()
            )
        except OSError:
            dropped.append(finding)
            continue
        (verified if finding.line <= length else dropped).append(finding)
    return verified, dropped


# -- incremental snapshot ----------------------------------------------------


def _snapshot_path(repo: Path, task: str) -> Path:
    digest = hashlib.sha1(str(repo.resolve()).encode("utf-8")).hexdigest()[:16]
    return cache_dir() / f"{digest}-{task}.json"


def _snapshot(sandbox: Sandbox) -> dict[str, list[int]]:
    files: dict[str, list[int]] = {}
    for path in sandbox.walk(limit=MAX_SNAPSHOT_FILES):
        if path.name.endswith(".pyc"):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        files[sandbox.relative(path)] = [int(stat.st_mtime), int(stat.st_size)]
    return files


def incremental_preface(repo: Path, task: str, sandbox: Sandbox) -> str:
    """Tell the model what changed since this task last ran here."""
    if task in NON_INCREMENTAL_TASKS:
        return ""
    path = _snapshot_path(repo, task)
    try:
        previous = json.loads(path.read_text(encoding="utf-8")).get("files") or {}
    except (OSError, json.JSONDecodeError):
        return ""
    current = _snapshot(sandbox)
    changed = [
        name for name, stat in current.items() if previous.get(name) != stat
    ]
    if not changed:
        return ""
    if len(previous) and len(changed) / len(previous) > 0.5:
        return (
            f"距上次审查已有 {len(changed)}/{len(previous)} 个文件发生变化，"
            "超出增量复审阈值，按全新审查处理。"
        )
    lines = [f"距上次审查变更 {len(changed)} 个文件，请优先复核这些文件："]
    lines.extend(f"- `{name}`" for name in sorted(changed)[:20])
    if len(changed) > 20:
        lines.append(f"- 其余 {len(changed) - 20} 个文件未列出")
    return "\n".join(lines)


def remember_review(repo: Path, task: str, sandbox: Sandbox) -> None:
    """Store the file snapshot so the next run of this task is incremental.

    Skipped when the configured cache directory sits inside the reviewed
    repository: a review must never write into what it is reviewing.
    """
    if task in NON_INCREMENTAL_TASKS:
        return
    cache = cache_dir().resolve()
    if cache == sandbox.root or sandbox.root in cache.parents:
        return
    path = _snapshot_path(repo, task)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"files": _snapshot(sandbox)}, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError:
        return


# -- the run -----------------------------------------------------------------


def _evidence_preface(digest: str) -> str:
    return (
        "以下是只读取证阶段收集的证据清单，请据此撰写最终报告；"
        "证据未覆盖的部分写进「未能确认」。\n\n"
        f"{digest or '（取证阶段没有产出内容）'}\n\n"
    )


async def run_review(
    task: str,
    config: Config,
    params: dict[str, str],
    *,
    sandbox: Sandbox,
    preface: str = "",
    model: str | None = None,
    on_text: Callable[[str], None] | None = None,
    on_tool: Callable[[str, dict], None] | None = None,
) -> tuple[str, bool]:
    """Run the model work and return ``(report, truncated)``.

    With ``EXHIBIT_EXPLORE_MODEL`` set, a cheap model collects evidence first
    and the main model writes from the capped digest, so the expensive context
    stays small. The report pass gets no tools: it reads evidence only.
    """
    if config.explore_model:
        reader = build_agent(
            task,
            config,
            config.explore_model,
            sandbox=sandbox,
            prompt_override=get_evidence_prompt(params.get("repo_path") or "."),
        )
        digest, _ = await run_agent(
            reader, get_user_prompt(task, params), on_tool=on_tool
        )
        preface = preface + _evidence_preface(digest[:EVIDENCE_CHARS])

    writer = build_agent(
        task,
        config,
        model,
        sandbox=sandbox,
        tools=not config.explore_model,
    )
    prompt = preface + get_user_prompt(task, params)
    return await run_agent(writer, prompt, on_text=on_text, on_tool=on_tool)


async def run_task(
    task: str,
    params: dict[str, str],
    config: Config,
    *,
    on_text: Callable[[str], None] | None = None,
    on_tool: Callable[[str, dict], None] | None = None,
    on_status: Callable[[str], None] | None = None,
) -> ReviewResult:
    """Run one review end to end.

    Args:
        task: One of ``agent.prompt_loader.TASKS``.
        params: ``repo_path`` plus any ``commit_range`` / ``branch`` scope.
        config: The runtime configuration.
        on_text: Receives the report as it streams.
        on_tool: Receives each tool call, for progress output.
        on_status: Receives human progress lines.
    """
    status = on_status or (lambda _message: None)
    repo_path = Path(params.get("repo_path") or ".").resolve()
    if not repo_path.is_dir():
        raise ValueError(f"目标路径不存在或不是目录：{repo_path}")
    sandbox = Sandbox.create(repo_path)

    if task == "review_git":
        scope = inspect_git_review_scope(
            sandbox,
            commit_range=params.get("commit_range", ""),
            branch=params.get("branch", ""),
        )
        if scope.empty:
            report = empty_git_review_report(scope)
            return ReviewResult(report=report, empty=True)
        untracked_only_diff = not (
            params.get("commit_range") or params.get("branch")
        )
        if scope.untracked_files and untracked_only_diff:
            params = dict(params)
            params["untracked_hint"] = "\n".join(
                f"- 未跟踪文件（新增）：{path}" for path in scope.untracked_files
            )

    status(f"审查任务：{task}")
    preface = incremental_preface(repo_path, task, sandbox)
    if preface:
        status("发现上次审查记录，只复核变更部分")

    report, truncated = await run_review(
        task,
        config,
        params,
        sandbox=sandbox,
        preface=preface,
        model=params.get("model") or None,
        on_text=on_text,
        on_tool=on_tool,
    )
    if not report:
        raise ValueError("模型没有产出报告内容，请调整参数后重试")
    if truncated:
        report += TRUNCATION_NOTE

    findings, dropped = verify_findings(parse_findings(report), sandbox)
    remember_review(repo_path, task, sandbox)
    return ReviewResult(
        report=report,
        findings=findings,
        dropped=dropped,
        truncated=truncated,
    )


__all__ = [
    "EVIDENCE_CHARS",
    "Finding",
    "NON_INCREMENTAL_TASKS",
    "ReviewResult",
    "SEVERITIES",
    "empty_git_review_report",
    "incremental_preface",
    "parse_findings",
    "remember_review",
    "run_review",
    "run_task",
    "verify_findings",
]
