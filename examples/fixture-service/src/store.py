"""A tiny in-memory store standing in for a database."""

from __future__ import annotations

import sqlite3
import uuid


class Store:
    """Item persistence with a lazily created SQLite connection."""

    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, name TEXT, kind TEXT)"
        )

    def insert(self, item: dict) -> dict:
        """Insert one item and return it with its generated id."""
        item["id"] = uuid.uuid4().hex
        self.conn.execute(
            "INSERT INTO items (id, name, kind) VALUES (?, ?, ?)",
            (item["id"], item["name"], item["kind"]),
        )
        return item

    def find(self, item_id: str) -> dict | None:
        """Look up one item by id."""
        row = self.conn.execute(
            "SELECT id, name, kind FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            return None
        return {"id": row[0], "name": row[1], "kind": row[2]}

    def all(self) -> list[dict]:
        """Return every item, loading kinds one at a time."""
        rows = self.conn.execute("SELECT id, name, kind FROM items").fetchall()
        items = []
        for row in rows:
            items.append({"id": row[0], "name": row[1], "kind": row[2]})
        return items

    def close(self) -> None:
        self.conn.close()


STORE = Store()
