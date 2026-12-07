"""Run one agent reply and return the text the user should see."""

from __future__ import annotations

from collections.abc import Callable

from agentscope.agent import Agent
from agentscope.event import (
    EventType,
    TextBlockDeltaEvent,
    ToolCallDeltaEvent,
)
from agentscope.message import Msg, TextBlock

#: Appended when the model stops early, usually at its output token cap.
TRUNCATION_NOTE = (
    "\n\n> 报告可能因达到模型输出长度上限而被截断，"
    "可在 `.env` 中调大 `EXHIBIT_MAX_OUTPUT_TOKENS` 后重试。"
)


def parse_tool_args(fragment: str) -> dict:
    """Parse the accumulated JSON argument fragment of a tool call."""
    import json

    if not fragment:
        return {}
    try:
        parsed = json.loads(fragment)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def run_agent(
    agent: Agent,
    prompt: str,
    *,
    on_text: Callable[[str], None] | None = None,
    on_tool: Callable[[str, dict], None] | None = None,
) -> tuple[str, bool]:
    """Stream one reply; return ``(text, truncated)``.

    ``on_text`` receives the report as it streams. ``on_tool`` receives every
    tool call so a CLI can show progress without polluting the report.
    """
    final_text: list[str] = []
    # tool_call_id -> [tool name, accumulated JSON argument fragment]
    calls: dict[str, list[str]] = {}
    truncated = False

    async for event in agent.reply_stream(
        Msg(
            name="user",
            content=[TextBlock(type="text", text=prompt)],
            role="user",
        ),
        yield_final_msg=True,
    ):
        if isinstance(event, Msg):
            # The final assistant message is the authoritative text.
            text = (event.get_text_content() or "").strip()
            if text:
                final_text[:] = [text]
            continue

        event_type = getattr(event, "type", None)
        if event_type == EventType.TOOL_CALL_START:
            calls[getattr(event, "tool_call_id", "")] = [
                getattr(event, "tool_call_name", "tool"),
                "",
            ]
        elif event_type == EventType.TOOL_CALL_DELTA:
            if isinstance(event, ToolCallDeltaEvent):
                entry = calls.setdefault(
                    getattr(event, "tool_call_id", ""), ["tool", ""]
                )
                entry[1] += event.delta
        elif event_type == EventType.TOOL_CALL_END:
            if on_tool is not None:
                name, fragment = calls.get(
                    getattr(event, "tool_call_id", ""), ["tool", ""]
                )
                on_tool(name or "tool", parse_tool_args(fragment))
        elif event_type == EventType.TEXT_BLOCK_DELTA:
            if isinstance(event, TextBlockDeltaEvent) and event.delta:
                final_text.append(event.delta)
                if on_text is not None:
                    on_text(event.delta)
        elif event_type == EventType.REPLY_END:
            # A reply that ends without completing means the model hit its
            # output token limit; flag it instead of shipping a clipped file.
            if getattr(event, "finished_reason", None) != "completed":
                truncated = True

    text = "".join(final_text).strip()
    if not text:
        last_msg = agent._get_last_msg()  # noqa: SLF001
        if last_msg is not None:
            text = (last_msg.get_text_content() or "").strip()
    return text, truncated


__all__ = ["TRUNCATION_NOTE", "parse_tool_args", "run_agent"]
