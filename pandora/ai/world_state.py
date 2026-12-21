from __future__ import annotations

import time
from threading import Lock

from .models import WorldSnapshot


class WorldState:
    def __init__(self):
        self._lock = Lock()
        self._snapshot: WorldSnapshot | None = None

    def update(self, snapshot: WorldSnapshot) -> None:
        with self._lock:
            self._snapshot = snapshot

    def current(self) -> WorldSnapshot | None:
        with self._lock:
            return self._snapshot

    def status(self) -> dict:
        snapshot = self.current()
        return {
            "status": "ACTIVE" if snapshot is not None else "NO_DATA",
            "last_update": None if snapshot is None else snapshot.timestamp,
            "age_seconds": None if snapshot is None else max(0.0, time.time() - snapshot.timestamp),
            "map_id": None if snapshot is None else snapshot.map_id,
            "object_count": 0 if snapshot is None else len(snapshot.objects),
            "blocked": False if snapshot is None else snapshot.blocked,
            "detections": [
                {
                    "kind": obj.kind,
                    "position": {"x": obj.position.x, "y": obj.position.y},
                    "confidence": obj.confidence,
                    "bbox": obj.bbox,
                    "track_id": obj.track_id,
                }
                for obj in (() if snapshot is None else snapshot.objects)
            ],
        }
