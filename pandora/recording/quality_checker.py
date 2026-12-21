from __future__ import annotations

import json
from pathlib import Path


class DataQualityChecker:
    def check_session(self, session_dir: str | Path) -> dict:
        session_dir = Path(session_dir)
        frame_path = session_dir / "frames.jsonl"
        event_path = session_dir / "input_events.jsonl"
        frames = []
        events = []

        if frame_path.exists():
            for line in frame_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        frames.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        if event_path.exists():
            for line in event_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

        capture_failures = sum(bool(frame.get("capture_failure")) for frame in frames)
        resolution_mismatches = sum(
            bool(frame.get("resolution_mismatch")) for frame in frames
        )
        dropped = sum(bool(frame.get("dropped")) for frame in frames)
        frozen = sum(bool(frame.get("frozen")) for frame in frames)
        timestamp_errors = 0
        previous = None
        for frame in frames:
            timestamp = frame.get("timestamp_ns")
            if timestamp is None:
                timestamp_errors += 1
            elif previous is not None and timestamp < previous:
                timestamp_errors += 1
            previous = timestamp

        ambiguous_events = sum(
            frame.get("event_delta_ms") is not None
            and frame["event_delta_ms"] > 100.0
            for frame in frames
        )
        missing_frames = sum(
            frame.get("path") is None and not frame.get("capture_failure")
            for frame in frames
        )
        valid_samples = sum(
            frame.get("quality") == "valid"
            and not frame.get("frozen")
            and not frame.get("capture_failure")
            and not frame.get("dropped")
            for frame in frames
        )
        rejected_samples = len(frames) - valid_samples
        report = {
            "frame_count": len(frames),
            "input_event_count": len(events),
            "capture_failure_count": capture_failures,
            "resolution_mismatch_count": resolution_mismatches,
            "dropped_frame_count": dropped,
            "frozen_frame_count": frozen,
            "timestamp_error_count": timestamp_errors,
            "ambiguous_event_count": ambiguous_events,
            "missing_frame_count": missing_frames,
            "valid_sample_count": valid_samples,
            "rejected_sample_count": rejected_samples,
            "usable_for_training": valid_samples > 0
            and capture_failures == 0
            and resolution_mismatches == 0
            and dropped == 0
            and missing_frames == 0
            and timestamp_errors == 0,
        }
        report_path = session_dir / "quality.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        manifest_path = session_dir / "manifest.json"
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["quality"] = "usable" if report["usable_for_training"] else "rejected"
                manifest["quality_report"] = "quality.json"
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except (json.JSONDecodeError, OSError):
                pass
        return report
