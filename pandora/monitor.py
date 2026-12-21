from __future__ import annotations

import threading
import time

try:
    import psutil
except ImportError:
    psutil = None


class CaptureMonitor:
    def __init__(self, provider, timeout: float = 3.0, frozen_limit: float = 5.0):
        self.provider = provider
        self.timeout = timeout
        self.frozen_limit = frozen_limit
        self.last_digest = None
        self.last_frame_at = None
        self.last_received_at = None
        self.last_capture_latency = None
        self.running = False
        self.control_enabled = True
        self.error = None
        self.frame_count = 0
        self.unique_frame_count = 0
        self.last_frame = None
        self._lock = threading.Lock()
        self._timestamps = []
        self.capture_ms = None
        self.frame_size_bytes = None
        self.capture_timings = {}

    def start(self):
        self.running = True
        thread = threading.Thread(target=self.loop, name="pandora-capture", daemon=True)
        thread.start()

    def stop(self):
        self.running = False
        close = getattr(self.provider, "close", None)
        if close is not None:
            close()

    def latest_frame(self, max_age_seconds: float | None = None):
        with self._lock:
            frame = self.last_frame
            received_at = self.last_received_at
        if frame is None:
            return None
        if (
            max_age_seconds is not None
            and (received_at is None or time.time() - received_at > max_age_seconds)
        ):
            return None
        return frame

    def loop(self):
        reconnect_attempts = 0
        while self.running:
            started = time.monotonic()
            frame = self.provider.capture()
            latency = time.monotonic() - started

            now = time.time()
            if frame is None:
                with self._lock:
                    self.last_capture_latency = latency
                    self.control_enabled = False
                    self.error = "No new capture frame"
                if getattr(self.provider, "stream_healthy", False):
                    time.sleep(0.5)
                    continue
                reconnect_attempts += 1
                if reconnect_attempts <= 3:
                    if self.provider.reconnect():
                        reconnect_attempts = 0
                time.sleep(0.5)
                continue

            reconnect_attempts = 0
            with self._lock:
                self.frame_count += 1
                self.last_frame = frame
                self.last_capture_latency = latency
                self.capture_ms = getattr(frame, "timings", {}).get("capture_ms", latency * 1000.0)
                self.frame_size_bytes = getattr(frame, "size_bytes", None)
                self.capture_timings = getattr(frame, "timings", {})
                self._timestamps.append(now)
                self._timestamps = [x for x in self._timestamps if now - x <= 1.0]
                self.last_received_at = now
                if frame.digest != self.last_digest:
                    self.unique_frame_count += 1
                    self.last_digest = frame.digest
                    self.last_frame_at = now

                if self.last_frame_at is not None and now - self.last_frame_at >= self.frozen_limit:
                    self.control_enabled = False
                    self.error = "Capture is frozen"
                elif self.last_received_at is not None and now - self.last_received_at < self.timeout:
                    self.control_enabled = True
                    self.error = None

            time.sleep(0.01)

    def snapshot(self) -> dict:
        with self._lock:
            if psutil:
                process = psutil.Process()
                cpu_percent = process.cpu_percent(interval=None)
                ram_mb = process.memory_info().rss / 1024 / 1024
            else:
                cpu_percent = None
                ram_mb = None
            return {
                "provider": self.provider.name,
                "capture_source": (
                    self.last_frame.provider if self.last_frame is not None else self.provider.name
                ),
                "frame_resolution": (
                    f"{self.last_frame.width}x{self.last_frame.height}"
                    if self.last_frame is not None
                    and self.last_frame.width is not None
                    and self.last_frame.height is not None
                    else None
                ),
                "provider_error": getattr(self.provider, "error", None),
                "running": self.running,
                "control_enabled": self.control_enabled,
                "error": self.error,
                "frame_count": self.frame_count,
                "unique_frame_count": self.unique_frame_count,
                "fps": len(self._timestamps),
                "latency_seconds": self.last_capture_latency,
                "capture_ms": self.capture_ms,
                "capture_timings": dict(self.capture_timings),
                "frame_size_bytes": self.frame_size_bytes,
                "last_frame_age_seconds": None if self.last_received_at is None else time.time() - self.last_received_at,
                "cpu_percent": cpu_percent,
                "ram_mb": ram_mb,
            }
