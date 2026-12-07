"""Tests for the streaming layer."""

from __future__ import annotations

import asyncio

from agentscope.event import (
    ReplyEndEvent,
    TextBlockDeltaEvent,
    ToolCallDeltaEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
)
from agentscope.event._event import ReplyFinishedReason
from agentscope.message import Msg, TextBlock

from agent.streaming import parse_tool_args, run_agent


class _Agent:
    def __init__(self, events, last_msg: Msg | None = None) -> None:
        self.events = events
        self.last_msg = last_msg

    async def reply_stream(self, *_args, **_kwargs):
        for event in self.events:
            yield event

    def _get_last_msg(self) -> Msg | None:
        return self.last_msg


def _delta(text: str) -> TextBlockDeltaEvent:
    return TextBlockDeltaEvent(reply_id="r", block_id="b", delta=text)


def _end(reason: str) -> ReplyEndEvent:
    return ReplyEndEvent(
        reply_id="r",
        session_id="s",
        finished_reason=ReplyFinishedReason(reason),
    )


def _final(text: str) -> Msg:
    return Msg(
        name="assistant",
        role="assistant",
        content=[TextBlock(type="text", text=text)],
    )


def test_streamed_text_is_returned_when_there_is_no_final_message() -> None:
    text, truncated = asyncio.run(
        run_agent(_Agent([_delta("半"), _delta("句"), _end("completed")]), "hi")
    )

    assert text == "半句"
    assert truncated is False


def test_the_final_message_wins_over_streamed_text() -> None:
    agent = _Agent([_delta("草稿"), _final("最终"), _end("completed")])

    text, _ = asyncio.run(run_agent(agent, "hi"))

    assert text == "最终"


def test_last_message_is_used_when_nothing_streamed() -> None:
    agent = _Agent([_end("completed")], last_msg=_final("只在这里"))

    text, _ = asyncio.run(run_agent(agent, "hi"))

    assert text == "只在这里"


def test_an_unfinished_reply_is_flagged_as_truncated() -> None:
    _, truncated = asyncio.run(
        run_agent(_Agent([_delta("半截"), _end("exceed_max_iters")]), "hi")
    )

    assert truncated is True


def test_on_text_receives_every_chunk() -> None:
    seen: list[str] = []

    asyncio.run(
        run_agent(
            _Agent([_delta("a"), _delta("b"), _end("completed")]),
            "hi",
            on_text=seen.append,
        )
    )

    assert seen == ["a", "b"]


def test_on_tool_receives_the_parsed_arguments() -> None:
    seen: list[tuple[str, dict]] = []

    asyncio.run(
        run_agent(
            _Agent(
                [
                    ToolCallStartEvent(
                        reply_id="r",
                        tool_call_id="c1",
                        tool_call_name="read_file",
                    ),
                    ToolCallDeltaEvent(
                        reply_id="r",
                        tool_call_id="c1",
                        delta='{"path": "a.py"}',
                    ),
                    ToolCallEndEvent(reply_id="r", tool_call_id="c1"),
                    _end("completed"),
                ]
            ),
            "hi",
            on_tool=lambda name, args: seen.append((name, args)),
        )
    )

    assert seen == [("read_file", {"path": "a.py"})]


def test_parse_tool_args_tolerates_bad_json() -> None:
    assert parse_tool_args("") == {}
    assert parse_tool_args("{not json") == {}
    assert parse_tool_args("[1, 2]") == {}
    assert parse_tool_args('{"a": 1}') == {"a": 1}
