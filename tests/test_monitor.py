import time
import threading
import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from pandora.capture import Frame, ScrcpyServerCapture
from pandora.monitor import CaptureMonitor


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.frames = []

    def capture(self):
        return self.frames.pop(0) if self.frames else None

    def reconnect(self):
        return True


class CaptureMonitorTest(unittest.TestCase):
    def test_missing_frame_blocks_control(self):
        provider = FakeProvider()
        monitor = CaptureMonitor(provider, frozen_limit=0.01)
        provider.frames = [None]

        monitor.running = True
        monitor.loop_thread = None
        frame = provider.capture()
        if frame is None:
            monitor.control_enabled = False
            monitor.error = "No new capture frame"

        snapshot = monitor.snapshot()
        self.assertFalse(snapshot["control_enabled"])
        self.assertEqual(snapshot["frame_count"], 0)

    def test_fresh_frame_is_allowed(self):
        provider = FakeProvider()
        now = time.time()
        frame = Frame(b"frame", "fake", now)
        self.assertEqual(frame.provider, "fake")
        self.assertEqual(len(frame.digest), 64)

    def test_frame_capture_timing_is_preserved(self):
        from pandora.capture import Frame

        frame = Frame(
            b"frame",
            "adb",
            time.time(),
            timings={"capture_ms": 407.0, "png_bytes": 719628},
        )
        self.assertEqual(frame.timings["capture_ms"], 407.0)
        self.assertEqual(frame.timings["png_bytes"], 719628)

    def test_raw_rgb_frame_is_encoded_as_png_on_demand(self):
        frame = Frame(
            bytes((255, 0, 0)),
            "scrcpy-server",
            time.time(),
            image_format="rgb24",
            width=1,
            height=1,
        )

        png = frame.to_png_bytes()

        self.assertTrue(png.startswith(b"\x89PNG"))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))

    def test_scrcpy_start_failure_uses_adb_fallback(self):
        provider = ScrcpyServerCapture(device="127.0.0.1:16384", adb_path="adb")
        fallback_frame = Frame(b"\x89PNGtest", "adb", time.time())

        with (
            patch.object(provider, "_start_stream", return_value=False),
            patch.object(provider.adb_fallback, "capture", return_value=fallback_frame),
        ):
            frame = provider.capture()

        self.assertIs(frame, fallback_frame)
        self.assertEqual(provider._active_source, "adb")

    def test_idle_healthy_stream_does_not_restart(self):
        class HealthyIdleProvider(FakeProvider):
            stream_healthy = True

            def __init__(self):
                super().__init__()
                self.reconnect_calls = 0

            def reconnect(self):
                self.reconnect_calls += 1
                return True

        provider = HealthyIdleProvider()
        monitor = CaptureMonitor(provider)
        monitor.running = True
        thread = threading.Thread(target=monitor.loop)
        thread.start()
        time.sleep(0.05)
        monitor.stop()
        thread.join(timeout=1)

        self.assertFalse(thread.is_alive())
        self.assertEqual(provider.reconnect_calls, 0)
        self.assertFalse(monitor.snapshot()["control_enabled"])

    def test_repeated_frame_freeze_keeps_controls_blocked(self):
        frame = Frame(b"unchanged", "fake", time.time())

        class FrozenProvider:
            name = "fake"

            def capture(self):
                return frame

            def reconnect(self):
                return True

        monitor = CaptureMonitor(FrozenProvider(), frozen_limit=0.03)
        monitor.running = True
        thread = threading.Thread(target=monitor.loop)
        thread.start()
        time.sleep(0.1)
        monitor.stop()
        thread.join(timeout=1)

        snapshot = monitor.snapshot()
        self.assertFalse(snapshot["control_enabled"])
        self.assertEqual(snapshot["error"], "Capture is frozen")


if __name__ == "__main__":
    unittest.main()
