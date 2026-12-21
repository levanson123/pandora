from __future__ import annotations

import json
from urllib import request


class CoreApi:
    def __init__(self, base_url: str = "http://127.0.0.1:8765", timeout: float = 2.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def get_status(self) -> dict:
        with request.urlopen(f"{self.base_url}/status", timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def get_frame(self) -> dict:
        with request.urlopen(f"{self.base_url}/frame", timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def post(self, path: str, payload: dict | None = None) -> dict:
        body = json.dumps(payload or {}).encode("utf-8")
        req = request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with request.urlopen(req, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))
