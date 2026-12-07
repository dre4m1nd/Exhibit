"""Tests for the stdio protocol the TUI speaks."""

from __future__ import annotations

import io
import json

import pytest

import agent.serve as serve
from agent.review import Finding, ReviewResult


@pytest.fixture()
def drive(monkeypatch):
    """Feed protocol lines and return the emitted messages."""

    def run(lines: list[dict] | list[str], result: ReviewResult | None = None):
        stdin = io.StringIO(
            "\n".join(
                line if isinstance(line, str) else json.dumps(line)
                for line in lines
            )
            + "\n"
        )
        stdout = io.StringIO()
        monkeypatch.setattr(serve.sys, "stdin", stdin)
        monkeypatch.setattr(serve.sys, "stdout", stdout)
        monkeypatch.setattr(serve, "load_config", lambda: object())

        async def fake_run_task(_task, _params, _config, **options):
            options["on_status"]("审查", "任务：review_repo")
            options["on_tool"]("git_status", {})
            options["on_text"]("# 报告")
            return result or ReviewResult(report="# 报告")

        monkeypatch.setattr(serve, "run_task", fake_run_task)
        serve.serve("/repo")
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    return run


def test_one_review_emits_progress_report_findings_and_done(drive) -> None:
    result = ReviewResult(
        report="# 报告",
        findings=[Finding("high", "a.py", 1, "x"), Finding("low", "b.py", 2, "y")],
        dropped=[Finding("low", "ghost.py", 3, "z")],
    )

    events = drive(
        [{"type": "review", "task": "review_repo"}, {"type": "quit"}], result
    )

    assert [event["type"] for event in events] == [
        "status",
        "reset",
        "status",
        "tool_call",
        "token",
        "report",
        "findings",
        "done",
    ]
    findings = events[-2]
    assert findings["counts"] == {"high": 1, "medium": 0, "low": 1}
    assert findings["dropped"] == 1
    assert findings["empty"] is False


def test_an_unknown_task_is_reported_without_running(drive) -> None:
    events = drive([{"type": "review", "task": "nope"}, {"type": "quit"}])

    assert [event["type"] for event in events] == ["status", "error", "done"]
    assert "unknown task" in events[1]["message"]


def test_malformed_lines_are_ignored(drive) -> None:
    events = drive(["{not json", {"type": "unknown"}, {"type": "quit"}])

    assert [event["type"] for event in events] == ["status", "done"]


def test_stdin_close_ends_the_session(drive) -> None:
    events = drive([])

    assert [event["type"] for event in events] == ["status", "done"]


def test_a_failing_review_is_reported_and_the_session_survives(
    drive, monkeypatch
) -> None:
    stdin = io.StringIO(
        json.dumps({"type": "review", "task": "review_repo"})
        + "\n"
        + json.dumps({"type": "quit"})
        + "\n"
    )
    stdout = io.StringIO()
    monkeypatch.setattr(serve.sys, "stdin", stdin)
    monkeypatch.setattr(serve.sys, "stdout", stdout)
    monkeypatch.setattr(serve, "load_config", lambda: object())

    async def boom(*_args, **_kwargs):
        raise ValueError("模型没有产出报告内容")

    monkeypatch.setattr(serve, "run_task", boom)
    serve.serve("/repo")

    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [event["type"] for event in events] == [
        "status",
        "reset",
        "error",
        "done",
    ]
    assert "没有产出报告" in events[2]["message"]
