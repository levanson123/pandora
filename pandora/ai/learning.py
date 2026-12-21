from __future__ import annotations

import json
from pathlib import Path
from threading import Lock


class LearningEngine:
    """Records route efficiency, travel time, stuck events and farm results."""

    def __init__(self, path: str = "learning.json"):
        self.path = Path(path)
        self._lock = Lock()
        self._routes = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {"routes": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {"routes": {}}
        except (json.JSONDecodeError, OSError):
            return {"routes": {}}

    def record_route(
        self,
        route_name: str,
        travel_seconds: float,
        stuck_seconds: float = 0.0,
        farm_result: str | None = None,
    ) -> None:
        with self._lock:
            route = self._routes.setdefault("routes", {}).setdefault(route_name, {
                "attempts": 0,
                "travel_seconds": [],
                "stuck_seconds": [],
                "farm_results": [],
            })
            route["attempts"] += 1
            route["travel_seconds"].append(float(travel_seconds))
            route["stuck_seconds"].append(float(stuck_seconds))
            if farm_result is not None:
                route["farm_results"].append(farm_result)
            self.path.write_text(
                json.dumps(self._routes, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    def status(self) -> dict:
        with self._lock:
            return {
                "name": "LearningEngine",
                "status": "ACTIVE" if self.path.exists() else "READY",
                "route_count": len(self._routes.get("routes", {})),
            }
