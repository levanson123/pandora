from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class InputEvent:
    timestamp_ns: int
    kind: Literal["key_down", "key_up", "mouse_down", "mouse_up"]
    source: Literal["keyboard", "mouse"]
    name: str
    scan_code: int | None = None
    hold_duration_ms: float | None = None
    foreground_allowed: bool = True

    def to_dict(self) -> dict:
        result = {
            "timestamp_ns": self.timestamp_ns,
            "kind": self.kind,
            "source": self.source,
            "name": self.name,
            "foreground_allowed": self.foreground_allowed,
        }
        if self.scan_code is not None:
            result["scan_code"] = self.scan_code
        if self.hold_duration_ms is not None:
            result["hold_duration_ms"] = self.hold_duration_ms
        return result


@dataclass
class FrameRecord:
    frame_id: int
    timestamp_ns: int
    digest: str
    path: str | None
    width: int | None = None
    height: int | None = None
    frozen: bool = False
    dropped: bool = False
    capture_failure: bool = False
    note: str | None = None
