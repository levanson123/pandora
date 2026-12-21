from __future__ import annotations

import json
import shutil
import threading
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np


class MapJourneyRecorder:
    ALLOWED_HZ = (2, 3, 4, 5)

    def __init__(self, root: str | Path = "datasets/maps"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.active_session: Path | None = None
        self.status_text = "IDLE"
        self.hz = 3
        self._lock = threading.Lock()
        self._last_sample_monotonic_ns = 0
        self._last_position: tuple[float, float] | None = None
        self.sample_count = 0
        self.tracked_count = 0
        self.lost_count = 0
        self.total_displacement_px = 0.0
        self.auto_mode = True
        self.auto_started_count = 0

    def ensure_auto_session(self, vision_status: dict, hz: int = 3) -> dict | None:
        if not self.auto_mode:
            return None
        if self.active_session is not None:
            return None
        minimap_visible = any(
            item.get("kind") == "minimap"
            for item in vision_status.get("detections", [])
        )
        if not minimap_visible:
            return None
        manifest = self.start(
            name=f"map-auto-{int(time.time())}",
            hz=hz,
        )
        manifest["mode"] = "AUTO_MAP_ENTRY"
        self._write_manifest(manifest)
        self.auto_started_count += 1
        return manifest

    def start(self, name: str | None = None, hz: int = 3) -> dict:
        if type(hz) is not int or hz not in self.ALLOWED_HZ:
            raise ValueError("Map recording hz must be 2, 3, 4 or 5")
        if self.active_session is not None:
            raise RuntimeError("A map recording session is already active")
        suffix = name or f"map-{int(time.time())}"
        safe_name = "".join(
            character if character.isalnum() or character in "-_" else "_"
            for character in suffix
        )
        session_dir = self.root / safe_name
        session_dir.mkdir(parents=True, exist_ok=False)
        (session_dir / "minimap").mkdir()
        self.active_session = session_dir
        self.hz = hz
        self._last_sample_monotonic_ns = 0
        self._last_position = None
        self.sample_count = 0
        self.tracked_count = 0
        self.lost_count = 0
        self.total_displacement_px = 0.0
        manifest = {
            "schema_version": 1,
            "session_name": safe_name,
            "started_monotonic_ns": time.monotonic_ns(),
            "ended_monotonic_ns": None,
            "sampling_hz": hz,
            "recording": True,
            "sample_count": 0,
            "tracked_count": 0,
            "lost_count": 0,
            "total_displacement_px": 0.0,
        }
        (session_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.status_text = "RECORDING"
        return manifest

    def stop(self) -> dict | None:
        if self.active_session is None:
            return None
        manifest = self._read_manifest()
        manifest.update(
            {
                "ended_monotonic_ns": time.monotonic_ns(),
                "recording": False,
                "sample_count": self.sample_count,
                "tracked_count": self.tracked_count,
                "lost_count": self.lost_count,
                "total_displacement_px": round(self.total_displacement_px, 3),
            }
        )
        self._write_manifest(manifest)
        completed = self.active_session
        self.active_session = None
        self.status_text = "IDLE"
        self.auto_mode = False
        return manifest

    def record(
        self,
        frame,
        vision_status: dict,
    ) -> bool:
        if self.active_session is None:
            return False
        now_ns = time.monotonic_ns()
        interval_ns = 1_000_000_000 // self.hz
        with self._lock:
            if now_ns - self._last_sample_monotonic_ns < interval_ns:
                return False
            self._last_sample_monotonic_ns = now_ns

        if getattr(frame, "image_format", None) == "rgb24":
            bgr = cv2.cvtColor(
                np.frombuffer(frame.data, dtype=np.uint8).reshape(
                    frame.height,
                    frame.width,
                    3,
                ),
                cv2.COLOR_RGB2BGR,
            )
        else:
            image = cv2.imdecode(
                np.frombuffer(frame.data, dtype=np.uint8),
                cv2.IMREAD_COLOR,
            )
            bgr = image
        if bgr is None:
            return False

        minimap_detection = next(
            (
                item
                for item in vision_status.get("detections", [])
                if item.get("kind") == "minimap"
            ),
            None,
        )
        player = next(
            (
                item
                for item in vision_status.get("detections", [])
                if item.get("kind") == "player_minimap"
            ),
            None,
        )
        if minimap_detection is None:
            status = "LOST"
            x = None
            y = None
            confidence = 0.0
            minimap_bbox = None
        elif player is None:
            status = "LOST"
            x = None
            y = None
            confidence = 0.0
            minimap_bbox = tuple(minimap_detection["bbox"]) if minimap_detection.get("bbox") else None
        else:
            status = "TRACKING"
            position = player["position"]
            x = float(position["x"])
            y = float(position["y"])
            confidence = float(player["confidence"])
            minimap_bbox = tuple(minimap_detection["bbox"]) if minimap_detection.get("bbox") else None

        displacement_px = 0.0
        if status == "TRACKING" and x is not None and y is not None:
            with self._lock:
                if self._last_position is not None:
                    displacement_px = (
                        (x - self._last_position[0]) ** 2
                        + (y - self._last_position[1]) ** 2
                    ) ** 0.5
                    self.total_displacement_px += displacement_px
                self._last_position = (x, y)

        sample = {
            "sample_id": self.sample_count,
            "timestamp_wall_ns": time.time_ns(),
            "timestamp_monotonic_ns": now_ns,
            "status": status,
            "x": x,
            "y": y,
            "confidence": round(confidence, 3),
            "minimap_bbox": minimap_bbox,
            "displacement_px": round(displacement_px, 3),
            "marker_candidate": None if player is None else {
                "bbox": player.get("bbox"),
                "confidence": player.get("confidence"),
            },
        }
        minimap_path = None
        if minimap_bbox is not None:
            mx, my, mw, mh = minimap_bbox
            minimap_crop = bgr[my:my + mh, mx:mx + mw]
            if minimap_crop.size:
                minimap_path = (
                    self.active_session
                    / "minimap"
                    / f"{self.sample_count:08d}.png"
                )
                cv2.imwrite(str(minimap_path), minimap_crop)
                sample["minimap_image"] = str(minimap_path)

        with self._lock:
            self.sample_count += 1
            if status == "TRACKING":
                self.tracked_count += 1
            else:
                self.lost_count += 1

        sample_path = self.active_session / "samples.jsonl"
        with sample_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(sample, ensure_ascii=False) + "\n")
        manifest = self._read_manifest()
        manifest.update(
            {
                "sample_count": self.sample_count,
                "tracked_count": self.tracked_count,
                "lost_count": self.lost_count,
                "total_displacement_px": round(self.total_displacement_px, 3),
            }
        )
        self._write_manifest(manifest)
        return True

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "status": self.status_text,
                "active_session": str(self.active_session) if self.active_session else None,
                "hz": self.hz,
                "sample_count": self.sample_count,
                "tracked_count": self.tracked_count,
                "lost_count": self.lost_count,
                "total_displacement_px": round(self.total_displacement_px, 3),
                "last_position": list(self._last_position) if self._last_position else None,
                "auto_mode": self.auto_mode,
                "auto_started_count": self.auto_started_count,
            }

    def list_sessions(self) -> list[dict]:
        result = []
        if not self.root.exists():
            return result
        for session_dir in sorted(self.root.iterdir(), reverse=True):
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

    def export_session(self, session_name: str) -> Path | None:
        session_dir = self.root / session_name
        if not session_dir.is_dir():
            return None
        export_dir = self.root.parent / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        zip_path = export_dir / f"{session_name}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for file_path in session_dir.rglob("*"):
                if file_path.is_file():
                    archive.write(file_path, file_path.relative_to(session_dir))
        return zip_path

    def delete_session(self, session_name: str) -> bool:
        session_dir = self.root / session_name
        if not session_dir.is_dir() or session_dir == self.active_session:
            return False
        shutil.rmtree(session_dir)
        return True

    def _read_manifest(self) -> dict:
        if self.active_session is None:
            raise RuntimeError("No active map recording session")
        return json.loads(
            (self.active_session / "manifest.json").read_text(encoding="utf-8")
        )

    def _write_manifest(self, manifest: dict) -> None:
        if self.active_session is not None:
            (self.active_session / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
