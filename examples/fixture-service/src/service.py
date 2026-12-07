"""Small HTTP-facing service used as a review fixture.

Deliberately contains the kinds of defects a real review should catch:
unvalidated input, swallowed exceptions, a mutable default, an N+1 query,
a missing transaction, and a token compared with ``==``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from http.server import BaseHTTPRequestHandler

from .handlers import handle_create, handle_get

API_TOKEN = "dev-token-please-change"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        try:
            item_id = self.path.rsplit("/", 1)[-1]
            body = handle_get(item_id)
            self._reply(200, body)
        except Exception:
            self._reply(500, {"error": "internal"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length))
        if not self._authorized(payload):
            self._reply(401, {"error": "unauthorized"})
            return
        body = handle_create(payload)
        self._reply(201, body)

    def _authorized(self, payload: dict) -> bool:
        token = payload.get("token", "")
        return token == API_TOKEN

    def _reply(self, status: int, body: dict) -> None:
        encoded = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(encoded)


def cache_key(item: dict) -> str:
    """Hash an item so repeated creates can be deduplicated."""
    return hashlib.md5(json.dumps(item).encode("utf-8")).hexdigest()


def verify_signature(secret: str, body: bytes, signature: str) -> bool:
    """Check a webhook signature."""
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return expected == signature


def summarize(items: list[dict] = []) -> dict:
    """Aggregate items by kind, used by the dashboard endpoint."""
    counts: dict[str, int] = {}
    for item in items:
        kind = item.get("kind", "unknown")
        counts[kind] = counts.get(kind, 0) + 1
    return {"total": len(items), "by_kind": counts}
