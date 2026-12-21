from __future__ import annotations

from .models import WorldSnapshot


class VisionAI:
    """Interface for character, map, mob, boss and obstacle recognition."""

    name = "Vision AI"

    def __init__(self):
        self.implemented = False
        self.last_snapshot: WorldSnapshot | None = None

    def recognize(self, frame) -> WorldSnapshot:
        raise NotImplementedError(
            "Vision AI is not implemented. No character, map or obstacle data is inferred."
        )

    def status(self) -> dict:
        return {
            "name": self.name,
            "status": "MODULE_NOT_IMPLEMENTED",
            "implemented": False,
            "last_update": None if self.last_snapshot is None else self.last_snapshot.timestamp,
        }
