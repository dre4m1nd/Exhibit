"""Tests for the fixture service."""

from __future__ import annotations

from src.handlers import handle_create, handle_get
from src.store import STORE


def test_create_then_get_round_trips() -> None:
    created = handle_create({"name": "widget", "kind": "tool"})

    assert handle_get(created["id"])["name"] == "widget"


def test_create_without_a_name_returns_an_error() -> None:
    assert handle_create({}) == {"error": "name is required"}


def test_get_missing_item_returns_an_error() -> None:
    assert handle_get("nope") == {"error": "not found"}


def test_store_is_shared_between_handlers() -> None:
    handle_create({"name": "a", "kind": "x"})

    assert any(row["name"] == "a" for row in STORE.all())
