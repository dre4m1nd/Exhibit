"""Tests for the review flow: findings, pre-flight, and incremental snapshots."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

import agent.review as review
from agent.config import Config
from agent.review import (
    Finding,
    empty_git_review_report,
    incremental_preface,
    parse_findings,
    remember_review,
    run_task,
    verify_findings,
)
from agent.sandbox import Sandbox
from agent.tools.git import inspect_git_review_scope


def _config(**overrides) -> Config:
    base = dict(
        base_url="https://api.example.com/v1",
        api_key="k",
        model="m",
        max_iters=4,
    )
    base.update(overrides)
    return Config(**base)


@pytest.fixture()
def git_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "tracked.txt").write_text("one\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@e.com",
         "commit", "-qm", "init"],
        cwd=tmp_path,
        check=True,
    )
    return tmp_path



def _report(*findings: dict) -> str:
    """Build a report whose only machine-readable content is the findings block."""
    payload = json.dumps({"findings": list(findings)}, ensure_ascii=False)
    return f"# 报告\n\n```json\n{payload}\n```"


# -- findings ---------------------------------------------------------------


def test_a_report_without_a_findings_block_has_no_findings() -> None:
    assert parse_findings("# 报告\n没有清单。") == []


def test_the_last_findings_block_wins() -> None:
    old = _report({"severity": "low", "file": "a.py", "line": 1, "message": "旧"})
    new = _report({"severity": "high", "file": "b.py", "line": 2, "message": "新"})

    assert [item.message for item in parse_findings(old + "\n" + new)] == ["新"]


@pytest.mark.parametrize(
    ("severity", "expected"),
    [("high", "high"), ("HIGH", "high"), ("高", "high"),
     ("medium", "medium"), ("中", "medium"),
     ("low", "low"), ("低", "low")],
)
def test_severity_aliases_are_normalized(severity: str, expected: str) -> None:
    report = _report(
        {"severity": severity, "file": "a.py", "line": 1, "message": "x"}
    )

    assert parse_findings(report)[0].severity == expected


def test_malformed_findings_are_skipped() -> None:
    report = _report(
        {"file": "a.py", "line": 1},
        {"severity": "high", "file": "", "line": 1},
        {"severity": "high", "file": "a.py", "line": "x"},
        {"severity": "high", "file": "a.py", "line": 0},
    )

    assert parse_findings(report) == []


def test_unparseable_json_yields_no_findings() -> None:
    assert parse_findings("```json\n{broken\n```") == []


def test_windows_paths_are_normalized() -> None:
    report = _report(
        {"severity": "high", "file": "src\\app.py", "line": 1, "message": "x"}
    )

    assert parse_findings(report)[0].file == "src/app.py"


def test_verify_findings_drops_missing_files_and_bad_lines(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("line1\nline2\n", encoding="utf-8")
    sandbox = Sandbox.create(tmp_path)
    findings = [
        Finding("high", "a.py", 2, "ok"),
        Finding("low", "missing.py", 1, "no file"),
        Finding("low", "a.py", 99, "past end"),
        Finding("low", "../escape.py", 1, "outside"),
    ]

    verified, dropped = verify_findings(findings, sandbox)

    assert verified == [Finding("high", "a.py", 2, "ok")]
    assert len(dropped) == 3


# -- pre-flight -------------------------------------------------------------


def test_empty_git_report_lists_the_scope(git_repo: Path) -> None:
    scope = inspect_git_review_scope(Sandbox.create(git_repo))

    report = empty_git_review_report(scope)

    assert report.startswith("# Git 变更审查：未检测到变更")
    assert "未检测到工作区未提交改动" in report
    assert "## 结论" in report


def test_an_empty_diff_never_calls_a_model(git_repo: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(git_repo / "cfg"))
    monkeypatch.setattr(
        review, "run_agent", lambda *a, **k: pytest.fail("model was called")
    )

    result = asyncio.run(
        run_task("review_git", {"repo_path": str(git_repo)}, _config())
    )

    assert result.empty is True
    assert result.findings == []
    assert "未检测到变更" in result.report


# -- incremental snapshots --------------------------------------------------


def test_first_run_has_no_preface_then_reports_changes(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in ("a.py", "b.py"):
        (repo / name).write_text("x\n", encoding="utf-8")
    sandbox = Sandbox.create(repo)

    assert incremental_preface(repo, "review_repo", sandbox) == ""

    remember_review(repo, "review_repo", sandbox)
    assert incremental_preface(repo, "review_repo", sandbox) == ""

    (repo / "a.py").write_text("changed\n", encoding="utf-8")
    preface = incremental_preface(repo, "review_repo", sandbox)

    assert "变更 1 个文件" in preface
    assert "`a.py`" in preface


def test_git_reviews_are_never_incremental(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x\n", encoding="utf-8")
    sandbox = Sandbox.create(repo)

    remember_review(repo, "review_git", sandbox)

    assert incremental_preface(repo, "review_git", sandbox) == ""
    assert not list((tmp_path / "cfg").rglob("*-review_git.json"))


def test_a_full_rewrite_falls_back_to_a_fresh_review(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in ("a.py", "b.py"):
        (repo / name).write_text("x\n", encoding="utf-8")
    sandbox = Sandbox.create(repo)
    remember_review(repo, "review_repo", sandbox)

    for name in ("a.py", "b.py"):
        (repo / name).write_text("changed\n", encoding="utf-8")

    assert "按全新审查处理" in incremental_preface(repo, "review_repo", sandbox)


# -- the run ----------------------------------------------------------------


def _fake_model(monkeypatch, report: str, truncated: bool = False):
    monkeypatch.setattr(review, "build_agent", lambda *a, **k: object())
    calls: list[str] = []

    async def fake_run(_agent, prompt, **_kwargs):
        calls.append(prompt)
        return report, truncated

    monkeypatch.setattr(review, "run_agent", fake_run)
    return calls


def test_report_and_findings_come_back_verified(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    (tmp_path / "a.py").write_text("x\n", encoding="utf-8")
    report = (
        "# 报告\n\n```json\n"
        '{"findings":[{"severity":"high","file":"a.py","line":1,"message":"真"},'
        '{"severity":"low","file":"ghost.py","line":1,"message":"假"}]}\n```'
    )
    _fake_model(monkeypatch, report)

    result = asyncio.run(
        run_task("review_repo", {"repo_path": str(tmp_path)}, _config())
    )

    assert [item.message for item in result.findings] == ["真"]
    assert [item.file for item in result.dropped] == ["ghost.py"]


def test_truncated_reports_carry_a_warning(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    _fake_model(monkeypatch, "# 报告", truncated=True)

    result = asyncio.run(
        run_task("review_repo", {"repo_path": str(tmp_path)}, _config())
    )

    assert "被截断" in result.report


def test_an_empty_model_reply_is_an_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    _fake_model(monkeypatch, "")

    with pytest.raises(ValueError, match="没有产出报告"):
        asyncio.run(run_task("review_repo", {"repo_path": str(tmp_path)}, _config()))


def test_a_missing_repo_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="目标路径"):
        asyncio.run(
            run_task(
                "review_repo", {"repo_path": str(tmp_path / "nope")}, _config()
            )
        )


def test_two_phase_run_uses_the_explore_model_then_a_toolless_writer(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cfg"))
    built: list[tuple[str | None, bool]] = []

    def fake_build(_task, _config, model_name=None, **options):
        built.append((model_name, options.get("tools", True)))
        return object()

    async def fake_run(_agent, prompt, **_kwargs):
        return ("证据" if "证据清单" not in prompt else "# 报告"), False

    monkeypatch.setattr(review, "build_agent", fake_build)
    monkeypatch.setattr(review, "run_agent", fake_run)

    asyncio.run(
        run_task(
            "review_repo",
            {"repo_path": str(tmp_path)},
            _config(explore_model="cheap/model"),
        )
    )

    assert built[0] == ("cheap/model", True)
    assert built[1] == (None, False)


def test_untracked_only_diffs_are_hinted_to_the_model(
    git_repo: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(git_repo / "cfg"))
    (git_repo / "new.py").write_text("print('new')\n", encoding="utf-8")
    prompts = _fake_model(monkeypatch, "# 报告")

    asyncio.run(run_task("review_git", {"repo_path": str(git_repo)}, _config()))

    assert "未跟踪文件" in prompts[0]


def test_a_cache_directory_inside_the_repo_is_never_written(
    tmp_path: Path, monkeypatch
) -> None:
    """The review must not dirty what it reviews, whatever EXHIBIT_CONFIG_DIR says."""
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "cache"))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x\n", encoding="utf-8")
    sandbox = Sandbox.create(repo)

    remember_review(repo, "review_repo", sandbox)

    assert list(repo.rglob("*.json")) == []
    assert incremental_preface(repo, "review_repo", sandbox) == ""
