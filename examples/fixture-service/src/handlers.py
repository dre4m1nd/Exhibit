"""Request handlers: validation, persistence and lookup."""

from __future__ import annotations

from .store import STORE


def handle_create(payload: dict) -> dict:
    """Persist one item from a request payload."""
    name = payload.get("name")
    if not name:
        return {"error": "name is required"}
    item = {"name": name, "kind": payload.get("kind", "unknown")}
    STORE.insert(item)
    return {"id": item["id"], "name": item["name"]}


def handle_get(item_id: str) -> dict:
    """Return one stored item, or an error payload."""
    item = STORE.find(item_id)
    return item or {"error": "not found"}


def handle_list(kind: str = "") -> list[dict]:
    """Return every item, optionally filtered by kind."""
    rows = STORE.all()
    if kind:
        rows = [row for row in rows if row["kind"] == kind]
    return rows
