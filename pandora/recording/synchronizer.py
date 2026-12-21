from __future__ import annotations

from bisect import bisect_left
from .input_recorder import InputRecorder


class FrameInputSynchronizer:
    def __init__(self, input_recorder: InputRecorder, max_delta_ms: float = 100.0):
        self.input_recorder = input_recorder
        self.max_delta_ms = max_delta_ms

    def synchronize(self, frame_record: dict) -> dict:
        frame_ns = frame_record["timestamp_ns"]
        events = list(self.input_recorder.history)
        if not events:
            return {
                "held_keys": [],
                "event_delta_ms": None,
                "system_generated": False,
                "quality": "valid" if not frame_record["capture_failure"] else "invalid",
            }

        event_times = [event.timestamp_ns for event in events]
        index = bisect_left(event_times, frame_ns)
        candidates = []
        if index > 0:
            candidates.append(events[index - 1])
        if index < len(events):
            candidates.append(events[index])
        nearest = min(
            candidates,
            key=lambda event: abs(event.timestamp_ns - frame_ns),
            default=None,
        )
        delta_ms = None
        if nearest is not None:
            delta_ms = abs(nearest.timestamp_ns - frame_ns) / 1_000_000.0

        held = set()
        for event in events:
            if event.timestamp_ns > frame_ns:
                break
            if event.source != "keyboard":
                continue
            if event.kind == "key_down":
                held.add(event.name)
            elif event.kind == "key_up":
                held.discard(event.name)

        valid = (
            not frame_record["capture_failure"]
            and nearest is not None
            and delta_ms is not None
            and delta_ms <= self.max_delta_ms
        )
        return {
            "held_keys": sorted(held),
            "event_delta_ms": round(delta_ms, 3) if delta_ms is not None else None,
            "system_generated": False,
            "quality": "valid" if valid else ("valid" if not events else "invalid"),
        }
