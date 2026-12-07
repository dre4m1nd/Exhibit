"""Structured tool failures: what failed, why, and whether retrying helps.

A tool that fails used to return a Chinese string while AgentScope still marked
the call successful, so the TUI rendered failures in green and the model got no
machine-readable signal. Every failure now raises :class:`ToolFailure`, which
serializes to a JSON envelope with a stable ``code`` and a ``retryable`` flag.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

#: Failures the model cannot fix by changing its parameters.
FATAL_CODES = frozenset(
    {
        "out_of_sandbox",
        "protected_path",
        "binary_file",
        "not_a_repo",
    }
)

#: Failures caused by a bad argument; the model should correct and retry.
BAD_ARGUMENT_CODES = frozenset(
    {
        "invalid_argument",
        "invalid_regex",
        "not_found",
        "not_a_file",
        "not_a_directory",
    }
)

_T = TypeVar("_T", bound=Callable[..., Any])


class ToolFailure(ValueError):
    """A tool failure the model can act on.

    Subclasses ``ValueError`` so existing ``except ValueError`` call sites keep
    working; ``str()`` renders the JSON envelope the model receives.
    """

    def __init__(
        self,
        code: str,
        message: str,
        hint: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    @property
    def retryable(self) -> bool:
        """Whether correcting the arguments and retrying can succeed."""
        return self.code not in FATAL_CODES

    def payload(self) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "ok": False,
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.hint:
            envelope["hint"] = self.hint
        return envelope

    def render(self) -> str:
        return json.dumps(self.payload(), ensure_ascii=False)

    def __str__(self) -> str:  # noqa: D105 - the envelope is the message
        return self.render()


def guarded(tool: _T) -> _T:
    """Convert unexpected exceptions into structured tool failures.

    Tool bodies still raise :class:`ToolFailure` directly for expected cases;
    this wrapper only catches what a bad call site or a hostile filesystem
    produces, so the model always gets a code instead of a bare traceback.
    """

    @wraps(tool)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return tool(*args, **kwargs)
        except ToolFailure:
            raise
        except Exception as exc:  # noqa: BLE001 - reported to the model
            raise ToolFailure(
                "tool_error",
                f"{type(exc).__name__}: {exc}",
                "修正参数后重试；若重复失败，改用其他工具或缩小范围",
            ) from exc

    return wrapper  # type: ignore[return-value]


def argument(message: str, hint: str = "") -> ToolFailure:
    """A failure the model can fix by sending different arguments."""
    return ToolFailure("invalid_argument", message, hint)


def not_found(message: str, hint: str = "") -> ToolFailure:
    """A path the model asked about does not exist."""
    return ToolFailure("not_found", message, hint)


def out_of_sandbox(message: str, hint: str = "") -> ToolFailure:
    """The model asked for a path outside the workspace root."""
    return ToolFailure("out_of_sandbox", message, hint)


def protected(message: str, hint: str = "") -> ToolFailure:
    """The model asked for a path the workspace protects from writes."""
    return ToolFailure("protected_path", message, hint)


__all__ = [
    "BAD_ARGUMENT_CODES",
    "FATAL_CODES",
    "ToolFailure",
    "argument",
    "guarded",
    "not_found",
    "out_of_sandbox",
    "protected",
]
