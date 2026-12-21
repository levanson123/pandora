from __future__ import annotations

import json
from pathlib import Path

from .quality_checker import DataQualityChecker


class LearningPipeline:
    def __init__(self):
        self.quality_checker = DataQualityChecker()

    def prepare_session(self, session_dir: str | Path) -> dict:
        session_dir = Path(session_dir)
        quality = self.quality_checker.check_session(session_dir)
        prepared_path = session_dir / "imitation_dataset.jsonl"
        exported = 0
        if quality["usable_for_training"]:
            frame_path = session_dir / "frames.jsonl"
            with prepared_path.open("w", encoding="utf-8") as output:
                for line in frame_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    frame = json.loads(line)
                    if (
                        frame.get("quality") == "valid"
                        and not frame.get("frozen")
                        and not frame.get("capture_failure")
                        and not frame.get("dropped")
                    ):
                        output.write(json.dumps({
                            "frame_path": frame.get("path"),
                            "timestamp_ns": frame.get("timestamp_ns"),
                            "held_keys": frame.get("held_keys", []),
                            "event_delta_ms": frame.get("event_delta_ms"),
                            "system_generated": False,
                        }, ensure_ascii=False) + "\n")
                        exported += 1
        return {
            "prepared": exported > 0,
            "exported_sample_count": exported,
            "output_path": str(prepared_path) if exported > 0 else None,
            "training_evaluation": "NOT_RUN",
            "quality": quality,
        }
