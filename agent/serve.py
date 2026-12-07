"""The stdio JSON-line protocol the TUI speaks.

The TUI spawns this process once and sends review requests on stdin; every
progress and result event comes back on stdout. It is deliberately small: one
request type in, seven event types out.
"""

from __future__ import annotations

import asyncio
import json
import sys

from .config import load_config
from .prompt_loader import TASKS
from .review import run_task


def _send(message: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _status(phase: str, detail: str = "") -> None:
    _send({"type": "status", "phase": phase, "detail": detail})


async def _review(task: str, repo_path: str) -> None:
    _send({"type": "reset"})
    try:
        result = await run_task(
            task,
            {"repo_path": repo_path},
            load_config(),
            on_text=lambda text: _send({"type": "token", "text": text}),
            on_tool=lambda name, args: _send(
                {"type": "tool_call", "name": name, "args": args}
            ),
            on_status=_status,
        )
    except Exception as exc:  # noqa: BLE001 - the TUI renders the message
        _send(
            {
                "type": "error",
                "message": f"{type(exc).__name__}: {exc}",
            }
        )
        return

    _send({"type": "report", "markdown": result.report})
    counts = {"high": 0, "medium": 0, "low": 0}
    for finding in result.findings:
        counts[finding.severity] += 1
    _send(
        {
            "type": "findings",
            "counts": counts,
            "dropped": len(result.dropped),
            "empty": result.empty,
        }
    )


def serve(repo_path: str) -> int:
    """Read review requests until stdin closes or a quit message arrives."""
    _status("ready", f"就绪 · {repo_path}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(message, dict):
            continue

        kind = message.get("type")
        if kind == "quit":
            break
        if kind != "review":
            continue

        task = str(message.get("task") or "")
        if task not in TASKS:
            _send({"type": "error", "message": f"unknown task: {task}"})
            continue
        asyncio.run(_review(task, repo_path))

    _send({"type": "done"})
    return 0


__all__ = ["serve"]
