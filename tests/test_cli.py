"""Tests for the CLI: arguments, output channels, and exit codes."""

from __future__ import annotations

import json

import pytest

import agent.cli as cli
from agent.review import Finding, ReviewResult


def _result(*findings: Finding, dropped: tuple[Finding, ...] = ()) -> ReviewResult:
    return ReviewResult(
        report="# 报告\n\n内容",
        findings=list(findings),
        dropped=list(dropped),
    )


def _patch(monkeypatch, result: ReviewResult | Exception):
    monkeypatch.setattr(cli, "load_config", lambda: object())

    async def fake_run(*_args, **_kwargs):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(cli, "run_task", fake_run)


def test_defaults_to_a_repo_review() -> None:
    args = cli.build_parser().parse_args([])

    assert args.task == "review_repo"
    assert args.repo_path == "."
    assert args.fail_on == ""


def test_unknown_task_is_rejected() -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--task", "nope"])


def test_worst_severity_picks_the_highest() -> None:
    findings = [
        Finding("low", "a.py", 1, ""),
        Finding("high", "b.py", 2, ""),
        Finding("medium", "c.py", 3, ""),
    ]

    assert cli.worst_severity(findings) == "high"
    assert cli.worst_severity([]) == ""


def test_report_goes_to_stdout_and_progress_to_stderr(monkeypatch, capsys) -> None:
    _patch(monkeypatch, _result(Finding("low", "a.py", 1, "x")))

    code = cli.main([])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert captured.out.startswith("# 报告")
    assert "报告" not in captured.err


def test_findings_are_not_printed_but_an_invalid_citation_is_reported(
    monkeypatch, capsys
) -> None:
    _patch(
        monkeypatch,
        _result(
            Finding("low", "a.py", 1, "x"),
            dropped=(Finding("low", "ghost.py", 4, "y"),),
        ),
    )

    cli.main([])

    err = capsys.readouterr().err
    assert "已丢弃 1 条" in err
    assert "ghost.py:4" in err


def test_fail_on_trips_the_gate(monkeypatch, capsys) -> None:
    _patch(monkeypatch, _result(Finding("high", "a.py", 1, "x")))

    code = cli.main(["--fail-on", "medium"])

    assert code == cli.EXIT_GATE_FAILED
    assert "质量门禁未通过" in capsys.readouterr().err


def test_fail_on_passes_when_nothing_is_that_severe(
    monkeypatch, capsys
) -> None:
    _patch(monkeypatch, _result(Finding("low", "a.py", 1, "x")))

    assert cli.main(["--fail-on", "high"]) == cli.EXIT_OK


def test_fail_on_ignores_a_report_without_findings(monkeypatch) -> None:
    _patch(monkeypatch, _result())

    assert cli.main(["--fail-on", "low"]) == cli.EXIT_OK


def test_errors_exit_nonzero_and_print_to_stderr(monkeypatch, capsys) -> None:
    _patch(monkeypatch, ValueError("目标路径不存在或不是目录：/nope"))

    code = cli.main([])

    captured = capsys.readouterr()
    assert code == cli.EXIT_ERROR
    assert captured.out == ""
    assert "目标路径不存在" in captured.err


def test_json_artifact_contains_findings_and_dropped(
    monkeypatch, tmp_path, capsys
) -> None:
    _patch(
        monkeypatch,
        _result(
            Finding("high", "a.py", 2, "真"),
            dropped=(Finding("low", "ghost.py", 4, "假"),),
        ),
    )
    target = tmp_path / "out" / "findings.json"

    cli.main(["--json", str(target)])

    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["findings"][0]["file"] == "a.py"
    assert payload["dropped"][0]["file"] == "ghost.py"
    assert payload["truncated"] is False
    assert "findings 已写入" in capsys.readouterr().err
