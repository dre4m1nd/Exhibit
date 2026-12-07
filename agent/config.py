"""Runtime configuration, read from the environment (and a repo-root ``.env``)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .providers import PROVIDERS, validate_base_url

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-5.4-mini"
DEFAULT_MAX_ITERS = 40
DEFAULT_MAX_OUTPUT_TOKENS = 16_000
DEFAULT_MAX_TOTAL_TOKENS = 200_000
DEFAULT_TIMEOUT = 600.0
OPENROUTER_API_KEY = "OPENROUTER_API_KEY"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = "openrouter/free"

#: ``.env`` lives next to the repository root, not inside the package.
_DOTENV_PATH = Path(__file__).resolve().parent.parent / ".env"


@dataclass(frozen=True)
class Config:
    """Everything one review run needs to reach a model."""

    base_url: str
    api_key: str
    model: str
    max_iters: int = DEFAULT_MAX_ITERS
    request_timeout: float = DEFAULT_TIMEOUT
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    max_total_tokens: int = DEFAULT_MAX_TOTAL_TOKENS
    #: Optional cheaper model for the evidence pass; empty means single-phase.
    explore_model: str = ""


def load_dotenv(path: Path | None = None) -> list[str]:
    """Load ``EXHIBIT_*`` / ``OPENROUTER_*`` pairs into the environment.

    Real environment variables win, so CI and an explicit export stay
    authoritative. Unknown keys are ignored on purpose: a stray ``PATH=`` in
    ``.env`` must not rewrite the process environment.
    """
    try:
        text = (path or _DOTENV_PATH).read_text(encoding="utf-8")
    except OSError:
        return []

    loaded: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or key in os.environ:
            continue
        if not key.startswith(("EXHIBIT_", "OPENROUTER_")):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ[key] = value
        loaded.append(key)
    return loaded


# One process per run, so a single import-time load is enough.
load_dotenv()


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def _env_int(name: str, default: int) -> int:
    return int(_env(name) or default)


def _env_float(name: str, default: float) -> float:
    return float(_env(name) or default)


def _resolve_provider() -> str:
    requested = _env("EXHIBIT_PROVIDER").lower()
    if requested:
        if requested not in PROVIDERS:
            choices = ", ".join(PROVIDERS)
            raise ValueError(
                f"unknown EXHIBIT_PROVIDER '{requested}', expected one of {choices}"
            )
        return requested
    return "openrouter" if _env(OPENROUTER_API_KEY) else "openai"


def load_config() -> Config:
    """Build the config from the environment.

    Raises:
        ValueError: No API key, or an endpoint that fails validation.
    """
    api_key = _env("EXHIBIT_API_KEY") or _env(OPENROUTER_API_KEY)
    if not api_key:
        raise ValueError(
            "EXHIBIT_API_KEY or OPENROUTER_API_KEY is required"
        )

    provider = _resolve_provider()
    known = PROVIDERS[provider]
    base_url = _env("EXHIBIT_BASE_URL") or known.base_url or DEFAULT_BASE_URL
    if provider == "openrouter" and not _env("EXHIBIT_BASE_URL"):
        base_url = OPENROUTER_BASE_URL
    base_url = validate_base_url(base_url, provider=provider)

    model = (
        _env("EXHIBIT_MODEL")
        or (OPENROUTER_MODEL if provider == "openrouter" else "")
        or (known.models[0] if known.models else "")
        or DEFAULT_MODEL
    )

    return Config(
        base_url=base_url,
        api_key=api_key,
        model=model,
        max_iters=_env_int("EXHIBIT_MAX_ITERS", DEFAULT_MAX_ITERS),
        request_timeout=_env_float("EXHIBIT_TIMEOUT", DEFAULT_TIMEOUT),
        max_output_tokens=_env_int(
            "EXHIBIT_MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS
        ),
        max_total_tokens=_env_int(
            "EXHIBIT_MAX_TOTAL_TOKENS", DEFAULT_MAX_TOTAL_TOKENS
        ),
        explore_model=_env("EXHIBIT_EXPLORE_MODEL"),
    )


def config_dir() -> Path:
    """The user-level directory for Exhibit's cache (never the reviewed repo)."""
    override = os.getenv("EXHIBIT_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    root = os.getenv("APPDATA") or Path.home()
    return Path(root) / "Exhibit"


def cache_dir() -> Path:
    """Where per-repository review snapshots live."""
    return config_dir() / "cache"


__all__ = ["Config", "cache_dir", "config_dir", "load_config", "load_dotenv"]
