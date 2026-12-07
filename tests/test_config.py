"""Tests for environment-driven configuration."""

from __future__ import annotations

import pytest

from agent.config import (
    DEFAULT_MODEL,
    OPENROUTER_BASE_URL,
    OPENROUTER_MODEL,
    Config,
    cache_dir,
    load_config,
    load_dotenv,
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "EXHIBIT_API_KEY",
        "EXHIBIT_BASE_URL",
        "EXHIBIT_MODEL",
        "EXHIBIT_PROVIDER",
        "EXHIBIT_MAX_ITERS",
        "EXHIBIT_TIMEOUT",
        "EXHIBIT_MAX_OUTPUT_TOKENS",
        "EXHIBIT_MAX_TOTAL_TOKENS",
        "EXHIBIT_EXPLORE_MODEL",
        "EXHIBIT_CONFIG_DIR",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_an_api_key_is_required() -> None:
    with pytest.raises(ValueError, match="EXHIBIT_API_KEY"):
        load_config()


def test_exhibit_key_uses_openai_defaults(monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_API_KEY", "k")

    config = load_config()

    assert config.base_url == "https://api.openai.com/v1"
    assert config.model == DEFAULT_MODEL
    assert config.max_iters == 40


def test_openrouter_key_uses_openrouter_defaults(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")

    config = load_config()

    assert config.base_url == OPENROUTER_BASE_URL
    assert config.model == OPENROUTER_MODEL


def test_provider_shorthand_supplies_endpoint_and_model(monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_API_KEY", "k")
    monkeypatch.setenv("EXHIBIT_PROVIDER", "deepseek")

    config = load_config()

    assert config.base_url == "https://api.deepseek.com/v1"
    assert config.model == "deepseek-chat"


def test_unknown_provider_lists_the_choices(monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_API_KEY", "k")
    monkeypatch.setenv("EXHIBIT_PROVIDER", "nope")

    with pytest.raises(ValueError, match="unknown EXHIBIT_PROVIDER"):
        load_config()


def test_builtin_providers_reject_loopback(monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_API_KEY", "k")
    monkeypatch.setenv("EXHIBIT_BASE_URL", "http://127.0.0.1:8000/v1")

    with pytest.raises(ValueError, match="https"):
        load_config()


def test_custom_provider_allows_loopback(monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_API_KEY", "k")
    monkeypatch.setenv("EXHIBIT_PROVIDER", "custom")
    monkeypatch.setenv("EXHIBIT_BASE_URL", "http://127.0.0.1:8000/v1")
    monkeypatch.setenv("EXHIBIT_MODEL", "local-model")

    config = load_config()

    assert config.base_url == "http://127.0.0.1:8000/v1"
    assert config.model == "local-model"


def test_budget_and_explore_overrides(monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_API_KEY", "k")
    monkeypatch.setenv("EXHIBIT_MAX_ITERS", "7")
    monkeypatch.setenv("EXHIBIT_MAX_TOTAL_TOKENS", "1234")
    monkeypatch.setenv("EXHIBIT_MAX_OUTPUT_TOKENS", "99")
    monkeypatch.setenv("EXHIBIT_TIMEOUT", "5")
    monkeypatch.setenv("EXHIBIT_EXPLORE_MODEL", "cheap")

    config = load_config()

    assert config.max_iters == 7
    assert config.max_total_tokens == 1234
    assert config.max_output_tokens == 99
    assert config.request_timeout == 5.0
    assert config.explore_model == "cheap"


def test_dotenv_does_not_override_the_environment(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXHIBIT_MODEL", "from-shell")
    env_file = tmp_path / ".env"
    env_file.write_text(
        "EXHIBIT_MODEL=from-file\nEXHIBIT_MAX_ITERS=9\nPATH=/nope\n",
        encoding="utf-8",
    )

    loaded = load_dotenv(env_file)

    assert loaded == ["EXHIBIT_MAX_ITERS"]
    assert "EXHIBIT_MODEL" not in loaded


def test_missing_dotenv_is_ignored(tmp_path) -> None:
    assert load_dotenv(tmp_path / "absent") == []


def test_cache_dir_honors_the_override(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("EXHIBIT_CONFIG_DIR", str(tmp_path))

    assert cache_dir() == tmp_path / "cache"


def test_config_defaults_are_review_friendly() -> None:
    config = Config(
        base_url="https://api.example.com/v1",
        api_key="k",
        model="m",
    )

    assert config.max_iters > 0
    assert config.max_total_tokens > 0
    assert config.explore_model == ""
