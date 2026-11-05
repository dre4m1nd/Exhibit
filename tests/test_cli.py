# -*- coding: utf-8 -*-
"""Tests for the agent CLI parser and its exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from agent.app import _build_parser, main


def test_repo_path_defaults_to_current_directory() -> None:
    args = _build_parser().parse_args([])
    assert args.repo_path == "."


def test_repo_path_accepts_an_arbitrary_project() -> None:
    args = _build_parser().parse_args(
        ["--repo-path", "D:/work/another-project", "--task", "review_repo"]
    )
    assert args.repo_path == "D:/work/another-project"
    assert args.task == "review_repo"


def test_task_mode_exits_nonzero_when_the_repo_is_missing(
    tmp_path: Path, capsys
) -> None:
    """CI gates run the headless task; a bad target must not report success."""
    code = main(
        ["--task", "arch_overview", "--repo-path", str(tmp_path / "missing")]
    )

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert code == 1
    assert [line["type"] for line in lines] == ["error", "done"]
