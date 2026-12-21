from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from .frame_recorder import FrameRecorder
from .input_recorder import InputRecorder


class DatasetManager:
    def __init__(self, root: str | Path = "datasets", frame_recorder=None, input_recorder=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.frame_recorder: FrameRecorder | None = frame_recorder
        self.input_recorder: InputRecorder | None = input_recorder
        self.active_session: Path | None = None
        self.status_text = "IDLE"

    def start_session(
        self,
        name: str | None = None,
        fps: int | None = None,
        record_inputs: bool = False,
    ) -> dict:
        from time import monotonic_ns, time

        if self.active_session is not None:
            raise RuntimeError("A recording session is already active")
        if fps is not None and self.frame_recorder is not None:
            self.frame_recorder.set_fps(fps)
        suffix = name or f"session-{int(time())}"
        safe_name = "".join(
            character if character.isalnum() or character in "-_" else "_"
            for character in suffix
        )
        session_dir = self.root / "sessions" / safe_name
        session_dir.mkdir(parents=True, exist_ok=False)
        (session_dir / "frames").mkdir()
        manifest = {
            "schema_version": 1,
            "session_name": safe_name,
            "started_monotonic_ns": monotonic_ns(),
            "ended_monotonic_ns": None,
            "recording": True,
            "paused": False,
            "frame_fps": None,
            "frame_count": 0,
            "capture_attempt_count": 0,
            "duplicate_frame_count": 0,
            "capture_failure_count": 0,
            "resolution_mismatch_count": 0,
            "dropped_frame_count": 0,
            "input_event_count": 0,
            "record_inputs": record_inputs,
            "quality": "pending",
        }
        (session_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.active_session = session_dir
        self.status_text = "RECORDING"
        if self.input_recorder is not None:
            self.input_recorder.set_session_dir(session_dir)
            if record_inputs:
                self.input_recorder.start()
        if self.frame_recorder is not None:
            self.frame_recorder.set_session_dir(session_dir)
            manifest["frame_fps"] = self.frame_recorder.fps
            self.frame_recorder.start()
            self._write_manifest(manifest)
        return manifest

    def pause(self) -> bool:
        if self.active_session is None:
            return False
        if self.input_recorder is not None:
            self.input_recorder.pause()
        if self.frame_recorder is not None:
            self.frame_recorder.pause()
        manifest = self._read_manifest()
        manifest["paused"] = True
        manifest["recording"] = True
        self._write_manifest(manifest)
        self.status_text = "PAUSED"
        return True

    def resume(self) -> bool:
        if self.active_session is None:
            return False
        if self.input_recorder is not None:
            self.input_recorder.resume()
        if self.frame_recorder is not None:
            self.frame_recorder.resume()
        manifest = self._read_manifest()
        manifest["paused"] = False
        manifest["recording"] = True
        self._write_manifest(manifest)
        self.status_text = "RECORDING"
        return True

    def stop(self) -> dict | None:
        if self.active_session is None:
            return None
        if self.frame_recorder is not None:
            self.frame_recorder.stop()
        if self.input_recorder is not None:
            self.input_recorder.stop()
        manifest = self._read_manifest()
        from time import monotonic_ns

        manifest["ended_monotonic_ns"] = monotonic_ns()
        manifest["recording"] = False
        manifest["paused"] = False
        manifest["frame_count"] = (
            self.frame_recorder.saved_frame_count
            if self.frame_recorder is not None
            else 0
        )
        manifest["capture_attempt_count"] = (
            self.frame_recorder.frame_count if self.frame_recorder is not None else 0
        )
        manifest["duplicate_frame_count"] = (
            self.frame_recorder.duplicate_count
            if self.frame_recorder is not None
            else 0
        )
        manifest["capture_failure_count"] = (
            self.frame_recorder.capture_failure_count
            if self.frame_recorder is not None
            else 0
        )
        manifest["resolution_mismatch_count"] = (
            self.frame_recorder.resolution_mismatch_count
            if self.frame_recorder is not None
            else 0
        )
        manifest["dropped_frame_count"] = (
            self.frame_recorder.dropped_count if self.frame_recorder is not None else 0
        )
        manifest["input_event_count"] = (
            self.input_recorder.event_count if self.input_recorder is not None else 0
        )
        manifest["quality"] = "pending"
        self._write_manifest(manifest)
        completed = self.active_session
        self.active_session = None
        self.status_text = "IDLE"
        return manifest

    def list_sessions(self) -> list[dict]:
        sessions_root = self.root / "sessions"
        if not sessions_root.exists():
            return []
        result = []
        for session_dir in sorted(sessions_root.iterdir(), reverse=True):
            manifest_path = session_dir / "manifest.json"
            if not manifest_path.exists():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["path"] = str(session_dir)
                result.append(manifest)
            except (json.JSONDecodeError, OSError):
                continue
        return result

    def delete_session(self, session_name: str) -> bool:
        session_dir = self.root / "sessions" / session_name
        if not session_dir.exists() or session_dir == self.active_session:
            return False
        shutil.rmtree(session_dir)
        return True

    def export_session(self, session_name: str) -> Path | None:
        session_dir = self.root / "sessions" / session_name
        if not session_dir.is_dir():
            return None
        export_dir = self.root / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        zip_path = export_dir / f"{session_name}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for file_path in session_dir.rglob("*"):
                if file_path.is_file():
                    archive.write(file_path, file_path.relative_to(session_dir))
        return zip_path

    def _read_manifest(self) -> dict:
        path = self.active_session / "manifest.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_manifest(self, manifest: dict) -> None:
        if self.active_session is not None:
            (self.active_session / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
