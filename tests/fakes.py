"""Test doubles for requests.Session."""
from __future__ import annotations

import json


class FakeResponse:
    def __init__(self, status_code=200, data=None, content=b"", headers=None, text=None):
        self.status_code = status_code
        self._data = data
        self.content = content if data is None else json.dumps(data).encode()
        self.headers = headers or {}
        self.text = text if text is not None else self.content.decode("utf-8", "replace")

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data

    @property
    def ok(self):
        return 200 <= self.status_code < 300


class FakeSession:
    """Routes requests by substring of the URL to a queue of responses."""

    def __init__(self, routes=None):
        self.routes = {k: list(v) if isinstance(v, list) else [v] for k, v in (routes or {}).items()}
        self.calls = []
        self.headers = {}
        self.cookies = {}

    def _pick(self, method, url, **kw):
        self.calls.append((method, url, kw))
        exact = [kv for kv in self.routes.items() if url.endswith(kv[0])]
        for key, queue in exact + list(self.routes.items()):
            if key in url:
                return queue.pop(0) if len(queue) > 1 else queue[0]
        return FakeResponse(404)

    def get(self, url, **kw):
        return self._pick("GET", url, **kw)

    def post(self, url, **kw):
        return self._pick("POST", url, **kw)
