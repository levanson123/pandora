from __future__ import annotations

import hashlib
import json
import queue
import threading
import time
from pathlib import Path

from .input_recorder import InputRecorder
from .synchronizer import FrameInputSynchronizer


class FrameRecorder:
    ALLOWED_FPS = (1, 2, 5, 10)

    def __init__(
        self,
        provider,
        input_recorder: InputRecorder,
        fps: int = 2,
        session_dir: str | Path | None = None,
        queue_size: int = 300,
        synchronizer: FrameInputSynchronizer | None = None,
        frame_source=None,
        expected_resolution: tuple[int, int] | None = None,
    ):
        if fps not in self.ALLOWED_FPS:
            raise ValueError("Frame FPS must be 1, 2, 5 or 10")
        self.provider = provider
        self.frame_source = frame_source
        self.expected_resolution = expected_resolution
        self.input_recorder = input_recorder
        self.fps = fps
        self.interval_seconds = 1.0 / fps
        self.session_dir = Path(session_dir) if session_dir is not None else None
        self.frames = queue.Queue(maxsize=queue_size)
        self.queue_overflow_count = 0
        self.frame_count = 0
        self.saved_frame_count = 0
        self.duplicate_count = 0
        self.resolution_mismatch_count = 0
        self.capture_failure_count = 0
        self.dropped_count = 0
        self.frozen_count = 0
        self._recording = False
        self._paused = False
        self._capture_thread = None
        self._writer_thread = None
        self._stop_event = threading.Event()
        self._capture_finished = threading.Event()
        self._lock = threading.Lock()
        self._last_digest = None
        self._synchronizer = synchronizer or FrameInputSynchronizer(input_recorder)

    def set_session_dir(self, session_dir: str | Path) -> None:
        self.session_dir = Path(session_dir)

    def set_fps(self, fps: int) -> None:
        if fps not in self.ALLOWED_FPS:
            raise ValueError("Frame FPS must be 1, 2, 5 or 10")
        with self._lock:
            if self._recording:
                raise RuntimeError("Cannot change frame FPS during recording")
            self.fps = fps
            self.interval_seconds = 1.0 / fps

    def start(self) -> bool:
        if self._recording:
            return True
        if self.session_dir is None:
            return False
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self._stop_event.clear()
        self._capture_finished.clear()
        with self._lock:
            self.frame_count = 0
            self.saved_frame_count = 0
            self.duplicate_count = 0
            self.resolution_mismatch_count = 0
            self.capture_failure_count = 0
            self.dropped_count = 0
            self.frozen_count = 0
            self.queue_overflow_count = 0
            self._last_digest = None
            self._recording = True
            self._paused = False
        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            name="pandora-frame-writer",
            daemon=True,
        )
        self._capture_thread = threading.Thread(
            target=self._capture_loop,
            name="pandora-frame-record",
            daemon=True,
        )
        self._writer_thread.start()
        self._capture_thread.start()
        return True

    def pause(self) -> None:
        with self._lock:
            self._paused = True

    def resume(self) -> None:
        with self._lock:
            self._paused = False

    def stop(self) -> None:
        with self._lock:
            self._recording = False
            self._paused = False
        self._stop_event.set()
        if self._capture_thread is not None:
            self._capture_thread.join(timeout=3.0)
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=3.0)
        self._capture_thread = None
        self._writer_thread = None

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "recording": self._recording,
                "paused": self._paused,
                "fps": self.fps,
                "frame_count": self.frame_count,
                "saved_frame_count": self.saved_frame_count,
                "duplicate_count": self.duplicate_count,
                "resolution_mismatch_count": self.resolution_mismatch_count,
                "capture_failure_count": self.capture_failure_count,
                "dropped_count": self.dropped_count,
                "frozen_count": self.frozen_count,
                "queue_depth": self.frames.qsize(),
                "queue_overflow_count": self.queue_overflow_count,
            }

    def _capture_loop(self) -> None:
        try:
            next_capture = time.monotonic()
            while not self._stop_event.is_set():
                now = time.monotonic()
                if now < next_capture:
                    time.sleep(min(0.01, next_capture - now))
                    continue
                next_capture = now + self.interval_seconds

                with self._lock:
                    paused = self._paused
                if paused:
                    continue

                started_ns = time.monotonic_ns()
                frame = (
                    self.frame_source()
                    if self.frame_source is not None
                    else self.provider.capture()
                )
                timestamp_ns = time.monotonic_ns()
                if frame is None:
                    with self._lock:
                        self.capture_failure_count += 1
                        frame_id = self.frame_count
                        self.frame_count += 1
                    record = {
                        "frame_id": frame_id,
                        "timestamp_ns": timestamp_ns,
                        "capture_started_ns": started_ns,
                        "digest": None,
                        "path": None,
                        "frozen": False,
                        "dropped": False,
                        "capture_failure": True,
                        "held_keys": [],
                        "event_delta_ms": None,
                        "system_generated": False,
                        "quality": "invalid",
                    }
                    self._enqueue(record)
                    continue

                with self._lock:
                    frame_id = self.frame_count
                    self.frame_count += 1
                width = getattr(frame, "width", None)
                height = getattr(frame, "height", None)
                if self.expected_resolution is not None and (
                    width,
                    height,
                ) != self.expected_resolution:
                    with self._lock:
                        self.resolution_mismatch_count += 1
                    self._enqueue({
                        "frame_id": frame_id,
                        "timestamp_ns": timestamp_ns,
                        "capture_started_ns": started_ns,
                        "digest": None,
                        "path": None,
                        "width": width,
                        "height": height,
                        "frozen": False,
                        "duplicate": False,
                        "dropped": False,
                        "capture_failure": False,
                        "resolution_mismatch": True,
                        "held_keys": [],
                        "event_delta_ms": None,
                        "system_generated": False,
                        "quality": "invalid",
                    })
                    continue

                digest = hashlib.sha256(frame.data).hexdigest()
                with self._lock:
                    frozen = digest == self._last_digest
                    if frozen:
                        self.frozen_count += 1
                        self.duplicate_count += 1
                    else:
                        self._last_digest = digest
                if frozen:
                    continue

                to_png_bytes = getattr(frame, "to_png_bytes", None)
                frame_data = to_png_bytes() if to_png_bytes is not None else frame.data
                self._enqueue({
                    "frame_id": frame_id,
                    "timestamp_ns": timestamp_ns,
                    "capture_started_ns": started_ns,
                    "digest": digest,
                    "path": None,
                    "width": width,
                    "height": height,
                    "frozen": frozen,
                    "duplicate": False,
                    "dropped": False,
                    "capture_failure": False,
                    "resolution_mismatch": False,
                    "held_keys": [],
                    "event_delta_ms": None,
                    "system_generated": False,
                    "quality": "pending",
                }, frame_data)
        finally:
            self._capture_finished.set()

    def _enqueue(self, record: dict, data: bytes | None = None) -> None:
        try:
            self.frames.put_nowait((record, data))
        except queue.Full:
            with self._lock:
                self.queue_overflow_count += 1
                self.dropped_count += 1

    def _writer_loop(self) -> None:
        frame_dir = self.session_dir / "frames"
        frame_dir.mkdir(parents=True, exist_ok=True)
        metadata_path = self.session_dir / "frames.jsonl"
        with metadata_path.open("a", encoding="utf-8") as stream:
            while True:
                try:
                    record, data = self.frames.get(timeout=0.1)
                    frame_id = record["frame_id"]
                    if data is not None:
                        extension = ".png" if data.startswith(b"\x89PNG") else ".bin"
                        frame_path = frame_dir / f"{frame_id:08d}{extension}"
                        frame_path.write_bytes(data)
                        record["path"] = str(frame_path)
                        with self._lock:
                            self.saved_frame_count += 1
                    synchronized = self._synchronizer.synchronize(record)
                    record.update(synchronized)
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                    stream.flush()
                    self.frames.task_done()
                except queue.Empty:
                    if (
                        self._capture_finished.is_set()
                        and self.frames.empty()
                    ):
                        break
