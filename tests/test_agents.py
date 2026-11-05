# -*- coding: utf-8 -*-
"""Tests for mode-specific chat-agent tool registration."""

from __future__ import annotations

import asyncio
import io
import json
import os

import pytest

from agentscope.event import TextBlockDeltaEvent
from agentscope.event import EventType, ReplyEndEvent
from agentscope.event._event import ReplyFinishedReason
from agentscope.event import (
    ToolCallDeltaEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
    ToolResultEndEvent,
)
from agentscope.message import Msg, TextBlock
from agentscope.message._block import ToolResultState
from agentscope.permission import PermissionBehavior

from agent import app as app_module
from agent import review_cache
from agent.agents import build_chat_agent
from agent.config import Config
from agent.credentials import SavedCredential
from agent.permissions import FileEditor
from agent.protocol import Emitter
from agent.session import SessionStore


@pytest.fixture()
def config() -> Config:
    return Config(
        base_url="https://api.example.com/v1",
        api_key="test-key",
        model="test-model",
        max_iters=1,
        request_timeout=1,
    )


def _tool_names(agent) -> set[str]:
    return {tool.name for tool in agent.toolkit.tool_groups[0].tools}


class _FakeReviewAgent:
    def __init__(self, events, last_msg: Msg | None = None) -> None:
        self.events = events
        self.last_msg = last_msg

    async def reply_stream(self, *_args, **_kwargs):
        for event in self.events:
            yield event

    def _get_last_msg(self) -> Msg | None:
        return self.last_msg


def _delta(text: str) -> TextBlockDeltaEvent:
    return TextBlockDeltaEvent(
        reply_id="reply-1",
        block_id="block-1",
        delta=text,
    )


def _reply_end(finished_reason: str) -> ReplyEndEvent:
    return ReplyEndEvent(
        reply_id="reply-1",
        session_id="session-1",
        finished_reason=ReplyFinishedReason(finished_reason),
    )


def _tool(agent, name: str):
    return next(
        tool for tool in agent.toolkit.tool_groups[0].tools if tool.name == name
    )


def _permission(agent, name: str, tool_input: dict):
    return asyncio.run(
        agent._engine.check_permission(_tool(agent, name), tool_input)  # noqa: SLF001
    )


def test_agent_mode_allows_staged_edits_without_a_framework_prompt(
    config, tmp_path
) -> None:
    """AgentScope must not park edits before ``FileEditor`` can gate them."""
    agent = build_chat_agent(
        config,
        [],
        mode="agent",
        editor=FileEditor(tmp_path, approved=True),
    )

    decision = _permission(agent, "write_file", {"path": "a.txt", "content": "x"})

    assert decision.behavior == PermissionBehavior.ALLOW


def test_plan_mode_keeps_framework_permissions_untouched(config, tmp_path) -> None:
    agent = build_chat_agent(
        config,
        [],
        mode="plan",
        editor=FileEditor(tmp_path, approved=True),
    )

    assert agent.state.permission_context.allow_rules == {}


def test_stream_agent_resets_once_per_tool_call(config) -> None:
    """Per-delta resets flooded the protocol without any TUI handler."""
    events = [
        ToolCallStartEvent(
            reply_id="r", tool_call_id="c1", tool_call_name="list_dir"
        ),
        ToolCallDeltaEvent(reply_id="r", tool_call_id="c1", delta="{"),
        ToolCallDeltaEvent(reply_id="r", tool_call_id="c1", delta="}"),
        ToolCallEndEvent(reply_id="r", tool_call_id="c1"),
        ToolResultEndEvent(
            reply_id="r", tool_call_id="c1", state=ToolResultState.SUCCESS
        ),
        _delta("报告"),
    ]
    agent = _FakeReviewAgent(events)
    output = io.StringIO()

    asyncio.run(
        app_module._stream_agent(
            agent, "arch_overview", {"repo_path": "."}, Emitter(output)
        )
    )

    kinds = [json.loads(line)["type"] for line in output.getvalue().splitlines()]
    assert kinds.count("reset") == 1


def test_session_config_honours_env_provider(monkeypatch, tmp_path) -> None:
    saved = {
        "deepseek": SavedCredential(
            provider="deepseek",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-chat",
            api_key="k1",
        ),
        "custom": SavedCredential(
            provider="custom",
            base_url="http://127.0.0.1:3425/v1",
            model="group/master",
            api_key="k2",
        ),
    }
    monkeypatch.setattr(app_module, "load_credentials", lambda: saved)
    monkeypatch.setenv("EXHIBIT_PROVIDER", "custom")
    store = SessionStore(tmp_path)

    config = app_module._session_config(store)

    assert config is not None
    assert config.base_url == "http://127.0.0.1:3425/v1"
    assert store.active.provider == "custom"
    # The chat loop resolves this before the first status event, so /status
    # never reports a null provider/model.
    assert store.status()["provider"] == "custom"
    assert store.status()["model"] == "group/master"


def test_login_hint_points_at_provider_when_several_are_saved(monkeypatch) -> None:
    monkeypatch.setattr(
        app_module, "load_credentials", lambda: {"a": None, "b": None}
    )

    assert "/provider" in app_module._login_hint()


def test_login_hint_points_at_login_without_saved_credentials(monkeypatch) -> None:
    monkeypatch.setattr(app_module, "load_credentials", lambda: {})

    assert "/login" in app_module._login_hint()


def test_agent_mode_registers_edit_tools(config, tmp_path) -> None:
    agent = build_chat_agent(
        config,
        [],
        mode="agent",
        editor=FileEditor(tmp_path, approved=True),
    )

    assert {"write_file", "replace_in_file"} <= _tool_names(agent)


def test_plan_mode_does_not_register_edit_tools(config, tmp_path) -> None:
    agent = build_chat_agent(
        config,
        [],
        mode="plan",
        editor=FileEditor(tmp_path, approved=True),
    )

    assert not {"write_file", "replace_in_file"} & _tool_names(agent)


def test_collect_review_uses_streamed_text_when_final_message_is_empty() -> None:
    agent = _FakeReviewAgent([_delta("## 架构总览\n"), _delta("最终报告")])

    report = asyncio.run(
        app_module._collect_review(
            agent,
            "arch_overview",
            {"repo_path": "."},
            Emitter(io.StringIO()),
        )
    )

    assert report == "## 架构总览\n最终报告"


def test_collect_review_prefers_final_message_over_streamed_text() -> None:
    final = Msg(
        name="Exhibit",
        content=[TextBlock(type="text", text="最终报告")],
        role="assistant",
    )
    agent = _FakeReviewAgent([_delta("中间文本"), final])

    report = asyncio.run(
        app_module._collect_review(
            agent,
            "arch_overview",
            {"repo_path": "."},
            Emitter(io.StringIO()),
        )
    )

    assert report == "最终报告"


def test_run_chat_review_emits_the_report_to_the_tui(
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    final = Msg(
        name="Exhibit",
        content=[TextBlock(type="text", text="## 架构总览\n最终报告")],
        role="assistant",
    )
    agent = _FakeReviewAgent([_delta("## 架构总览\n"), final])
    monkeypatch.setattr(app_module, "build_agent", lambda *_args: agent)
    output = io.StringIO()

    report = asyncio.run(
        app_module._run_chat_review(
            "arch_overview",
            config,
            {"repo_path": "."},
            Emitter(output),
        )
    )

    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert report == "## 架构总览\n最终报告"
    assert events[-2] == {
        "type": "chat_delta",
        "text": "## 架构总览\n最终报告",
    }
    assert events[-1] == {
        "type": "chat_done",
        "text": "## 架构总览\n最终报告",
    }


def test_collect_review_appends_truncation_warning_on_unfinished_reply() -> None:
    agent = _FakeReviewAgent(
        [_delta("## 架构总览\n"), _delta("报告正文"), _reply_end("exceed_max_iters")]
    )

    report = asyncio.run(
        app_module._collect_review(
            agent,
            "arch_overview",
            {"repo_path": "."},
            Emitter(io.StringIO()),
        )
    )

    assert report.startswith("## 架构总览\n报告正文")
    # The truncated report carries a remediation note rather than ending cleanly.
    assert "EXHIBIT_MAX_OUTPUT_TOKENS" in report


def test_collect_review_skips_warning_when_reply_completed() -> None:
    agent = _FakeReviewAgent(
        [_delta("完整报告"), _reply_end("completed")]
    )

    report = asyncio.run(
        app_module._collect_review(
            agent,
            "arch_overview",
            {"repo_path": "."},
            Emitter(io.StringIO()),
        )
    )

    assert report == "完整报告"
    assert "EXHIBIT_MAX_OUTPUT_TOKENS" not in report


def test_chat_once_rejects_an_empty_provider_reply() -> None:
    agent = _FakeReviewAgent([])

    with pytest.raises(ValueError, match="没有返回任何内容"):
        asyncio.run(
            app_module._chat_once(agent, "你好", Emitter(io.StringIO()))
        )



def test_stream_agent_warns_about_truncation_in_headless_mode() -> None:
    """A headless report must carry the same truncation note as chat mode."""
    agent = _FakeReviewAgent(
        [_delta("## 架构总览\n"), _reply_end("exceed_max_iters")]
    )

    report = asyncio.run(
        app_module._stream_agent(
            agent, "arch_overview", {"repo_path": "."}, Emitter(io.StringIO())
        )
    )

    assert report.startswith("## 架构总览")
    assert "EXHIBIT_MAX_OUTPUT_TOKENS" in report


def test_stream_agent_stays_silent_when_the_model_completes() -> None:
    agent = _FakeReviewAgent([_delta("完整报告"), _reply_end("completed")])

    report = asyncio.run(
        app_module._stream_agent(
            agent, "arch_overview", {"repo_path": "."}, Emitter(io.StringIO())
        )
    )

    assert report == "完整报告"


def test_chat_once_ignores_the_finished_reason() -> None:
    """Chat replies are conversational, so an early stop needs no note."""
    agent = _FakeReviewAgent([_delta("好的"), _reply_end("exceed_max_iters")])

    reply = asyncio.run(
        app_module._chat_once(agent, "你好", Emitter(io.StringIO()))
    )

    assert reply == "好的"


def test_session_config_honours_the_timeout_env(monkeypatch, tmp_path) -> None:
    credential = SavedCredential(
        provider="custom",
        base_url="http://127.0.0.1:3425/v1",
        model="group/master",
        api_key="k",
    )
    monkeypatch.setattr(
        app_module, "load_credentials", lambda: {"custom": credential}
    )
    monkeypatch.setenv("EXHIBIT_TIMEOUT", "42")
    monkeypatch.setenv("EXHIBIT_MAX_OUTPUT_TOKENS", "900")
    store = SessionStore(tmp_path)

    config = app_module._session_config(store)

    assert config is not None
    assert config.request_timeout == 42
    assert config.max_output_tokens == 900


def test_session_config_reuses_a_configured_session_without_disk(tmp_path) -> None:
    """Once a session has a credential, no saved file is needed."""
    store = SessionStore(tmp_path)
    store.active.configure(
        SavedCredential(
            provider="custom",
            base_url="http://127.0.0.1:3425/v1",
            model="group/master",
            api_key="k",
        )
    )

    config = app_module._session_config(store)

    assert config is not None
    assert config.model == "group/master"


class _StubChatAgent:
    """A chat agent whose reply stages one edit before answering."""

    def __init__(self, created: dict, path: str = "new.txt") -> None:
        self.created = created
        self.path = path

    async def reply_stream(self, *_args, **_kwargs):
        editor = self.created["editor"]
        editor.stage(editor.preview_write(self.path, "hi\n"), editor.session_id)
        yield _delta("我来写文件")

    def _get_last_msg(self) -> Msg | None:
        return None


def _drive_chat_loop(monkeypatch, tmp_path, messages, path="new.txt") -> tuple:
    """Run `_chat_loop` against canned protocol lines and a stub agent."""
    # `_chat_loop` builds its own editor, so capture the instance it uses.
    created: dict = {}
    real_editor = app_module.FileEditor

    def capture_editor(root):
        import sys
        print("CAP called", file=sys.stderr)
        created["editor"] = real_editor(root)
        return created["editor"]

    monkeypatch.setattr(app_module, "FileEditor", capture_editor)
    monkeypatch.setattr(
        app_module, "build_chat_agent", lambda *_a, **_k: _StubChatAgent(created, path)
    )
    # Drive the real `_session_config` by presenting one saved credential.
    monkeypatch.setattr(
        app_module,
        "load_credentials",
        lambda: {
            "custom": SavedCredential(
                provider="custom",
                base_url="http://127.0.0.1:3425/v1",
                model="group/master",
                api_key="k",
            )
        },
    )
    # `_chat_loop` writes EXHIBIT_REPO_ROOT directly; let the fixture restore it.
    monkeypatch.setenv("EXHIBIT_REPO_ROOT", str(tmp_path))
    stream = io.StringIO("".join(f"{json.dumps(m)}\n" for m in messages))
    monkeypatch.setattr(app_module.sys, "stdin", stream)
    output = io.StringIO()

    app_module._chat_loop(tmp_path, Emitter(output))

    return created["editor"], [
        json.loads(line) for line in output.getvalue().splitlines()
    ]



def test_session_scope_approval_trusts_the_session(monkeypatch, tmp_path) -> None:
    """`scope=session` must persist, so the next edit skips the prompt."""
    editor, events = _drive_chat_loop(
        monkeypatch,
        tmp_path,
        [
            {"type": "chat", "text": "写个文件"},
            {
                "type": "permission_response",
                "request_id": "edit-1",
                "approved": True,
                "scope": "session",
            },
            {"type": "chat", "text": "再写一次"},
        ],
    )

    assert editor.is_trusted("main") is True
    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "hi\n"
    requests = [e for e in events if e["type"] == "permission_request"]
    assert [e["request_id"] for e in requests] == ["edit-1"]
    assert requests[0]["trusted"] is False
    assert editor.pending is None


def test_stale_permission_response_is_ignored(monkeypatch, tmp_path) -> None:
    editor, events = _drive_chat_loop(
        monkeypatch,
        tmp_path,
        [
            {"type": "chat", "text": "写个文件"},
            {
                "type": "permission_response",
                "request_id": "edit-99",
                "approved": False,
            },
        ],
    )

    assert editor.pending is not None
    assert any(
        event.get("text") == "已忽略过期的确认请求" for event in events
    )


def test_rejected_permission_leaves_the_file_untouched(monkeypatch, tmp_path) -> None:
    editor, _events = _drive_chat_loop(
        monkeypatch,
        tmp_path,
        [
            {"type": "chat", "text": "写个文件"},
            {
                "type": "permission_response",
                "request_id": "edit-1",
                "approved": False,
                "scope": "once",
            },
        ],
    )

    assert editor.pending is None
    assert editor.is_trusted("main") is False
    assert not (tmp_path / "new.txt").exists()


@pytest.fixture()
def restore_repo_root():
    """`run()` writes EXHIBIT_REPO_ROOT directly; do not leak it to other tests."""
    previous = os.environ.get("EXHIBIT_REPO_ROOT")
    yield
    if previous is None:
        os.environ.pop("EXHIBIT_REPO_ROOT", None)
    else:
        os.environ["EXHIBIT_REPO_ROOT"] = previous


def test_two_phase_run_uses_the_explore_model_then_a_toolless_report(
    monkeypatch: pytest.MonkeyPatch,
    config: Config,
    tmp_path,
    restore_repo_root,
) -> None:
    """EXHIBIT_EXPLORE_MODEL must split the run without breaking the report."""
    monkeypatch.setenv("EXHIBIT_EXPLORE_MODEL", "auto/free")
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(app_module, "load_config", lambda: config)
    built: list[tuple[str | None, dict]] = []
    streamed: list[dict] = []

    def fake_build(task, config, model_name=None, **options):
        built.append((model_name, options))
        return object()

    async def fake_stream(agent, task, params, emitter, **options):
        streamed.append(options)
        return "证据：pom.xml:1 是 Maven 聚合根" if options.get("emit_report") is False else "报告"

    monkeypatch.setattr(app_module, "build_agent", fake_build)
    monkeypatch.setattr(app_module, "_stream_agent", fake_stream)

    asyncio.run(
        app_module.run(
            "arch_overview",
            {"repo_path": "."},
            Emitter(io.StringIO()),
        )
    )

    assert built[0][0] == "auto/free"
    assert "prompt_override" in built[0][1]
    assert built[-1][0] is None
    assert built[-1][1]["tools"] is False
    assert streamed[0]["emit_report"] is False
    assert "证据：pom.xml:1" in streamed[-1]["preface"]


def test_single_phase_run_is_unchanged_without_the_env_var(
    monkeypatch: pytest.MonkeyPatch,
    config: Config,
    tmp_path,
    restore_repo_root,
) -> None:
    monkeypatch.delenv("EXHIBIT_EXPLORE_MODEL", raising=False)
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(app_module, "load_config", lambda: config)
    built: list[dict] = []
    monkeypatch.setattr(
        app_module,
        "build_agent",
        lambda task, config, model_name=None, **options: built.append(options) or object(),
    )

    async def fake_stream(agent, task, params, emitter, **options):
        built.append(options)
        return "报告"

    monkeypatch.setattr(app_module, "_stream_agent", fake_stream)
    asyncio.run(
        app_module.run("arch_overview", {"repo_path": "."}, Emitter(io.StringIO()))
    )

    assert len(built) == 2  # one build + one stream, no evidence pass


def test_empty_report_does_not_refresh_the_review_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    config: Config,
    tmp_path,
    restore_repo_root,
) -> None:
    """A run without a report must not mark its files as already reviewed."""
    monkeypatch.delenv("EXHIBIT_EXPLORE_MODEL", raising=False)
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(app_module, "load_config", lambda: config)
    monkeypatch.setattr(app_module, "build_agent", lambda *_args, **_kw: object())

    async def empty_stream(*_args, **_kwargs):
        return ""

    monkeypatch.setattr(app_module, "_stream_agent", empty_stream)

    ok = asyncio.run(
        app_module.run(
            "arch_overview", {"repo_path": str(tmp_path)}, Emitter(io.StringIO())
        )
    )

    assert ok is False
    assert review_cache.load(tmp_path, "arch_overview") is None


def test_written_report_refreshes_the_review_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    config: Config,
    tmp_path,
    restore_repo_root,
) -> None:
    monkeypatch.delenv("EXHIBIT_EXPLORE_MODEL", raising=False)
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(app_module, "load_config", lambda: config)
    monkeypatch.setattr(app_module, "build_agent", lambda *_args, **_kw: object())

    async def report_stream(*_args, **_kwargs):
        return "报告"

    monkeypatch.setattr(app_module, "_stream_agent", report_stream)

    ok = asyncio.run(
        app_module.run(
            "arch_overview", {"repo_path": str(tmp_path)}, Emitter(io.StringIO())
        )
    )

    assert ok is True
    assert review_cache.load(tmp_path, "arch_overview") is not None


def test_two_phase_status_names_the_model_that_writes_the_report(
    monkeypatch: pytest.MonkeyPatch,
    config: Config,
    tmp_path,
    restore_repo_root,
) -> None:
    """A --model override must show up in the status line, not config.model."""
    monkeypatch.setenv("EXHIBIT_EXPLORE_MODEL", "auto/free")
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(app_module, "load_config", lambda: config)
    monkeypatch.setattr(app_module, "build_agent", lambda *_args, **_kw: object())

    async def report_stream(*_args, **_kwargs):
        return "报告"

    monkeypatch.setattr(app_module, "_stream_agent", report_stream)
    stream = io.StringIO()

    asyncio.run(
        app_module.run(
            "arch_overview",
            {"repo_path": str(tmp_path), "model": "override-model"},
            Emitter(stream),
        )
    )

    statuses = [
        json.loads(line)["detail"]
        for line in stream.getvalue().splitlines()
        if json.loads(line)["type"] == "status"
    ]
    assert "写报告：override-model" in statuses
