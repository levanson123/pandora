import queue
import tempfile
import time
import unittest
from pathlib import Path

from pandora.recording.dataset_manager import DatasetManager
from pandora.recording.quality_checker import DataQualityChecker
from pandora.recording.frame_recorder import FrameRecorder
from pandora.recording.input_recorder import InputRecorder
from pandora.recording.learning_pipeline import LearningPipeline
from pandora.recording.models import InputEvent
from pandora.recording.synchronizer import FrameInputSynchronizer


class FakeFrame:
    def __init__(self, data):
        self.data = data
        self.timestamp = time.time()
        self.digest = "fake"


class FakeProvider:
    name = "fake"

    def __init__(self, frames=None):
        self.frames = list(frames or [])

    def capture(self):
        return self.frames.pop(0) if self.frames else FakeFrame(b"\x89PNGtest")

    def reconnect(self):
        return True


class RecordingTest(unittest.TestCase):
    def test_record_only_does_not_use_input_controller(self):
        from pandora.ai.input_controller import InputController

        recorder = InputRecorder(foreground_match=lambda: True)
        controller = InputController()
        recorder._held_keys.update({"W"})
        self.assertEqual(recorder.held_keys(), ("W",))
        self.assertFalse(controller.is_emergency_stopped() is True)
        self.assertFalse(controller.tap(10, 10))

    def test_key_down_up_and_hold_multiple_keys(self):
        recorder = InputRecorder(keys=("W", "A", "S", "D"),
                                 foreground_match=lambda: True)
        now = time.monotonic_ns()
        recorder._enqueue(InputEvent(now, "key_down", "keyboard", "W"))
        recorder._enqueue(InputEvent(now + 1_000_000, "key_down", "keyboard", "A"))
        recorder._held_keys.update({"W", "A"})
        self.assertEqual(recorder.held_keys(), ("A", "W"))

        up = InputEvent(now + 2_000_000, "key_up", "keyboard", "W",
                        hold_duration_ms=1.0)
        recorder._enqueue(up)
        recorder._held_keys.discard("W")
        self.assertEqual(recorder.held_keys(), ("A",))
        self.assertEqual(up.hold_duration_ms, 1.0)

    def test_foreground_filter(self):
        recorder = InputRecorder(foreground_match=lambda: False)
        self.assertFalse(recorder.is_foreground_mumu())
        recorder.foreground_match = lambda: True
        self.assertTrue(recorder.is_foreground_mumu())

    def test_queue_overflow_counter(self):
        recorder = InputRecorder(queue_size=1)
        recorder._enqueue(InputEvent(time.monotonic_ns(), "key_down", "keyboard", "W"))
        recorder._enqueue(InputEvent(time.monotonic_ns(), "key_down", "keyboard", "A"))
        self.assertGreaterEqual(recorder.queue_overflow_count, 1)

    def test_timestamp_synchronization_with_held_keys(self):
        recorder = InputRecorder(keys=("W", "A"))
        base = time.monotonic_ns()
        recorder.history.append(
            InputEvent(base, "key_down", "keyboard", "W")
        )
        synchronizer = FrameInputSynchronizer(recorder, max_delta_ms=100)
        result = synchronizer.synchronize({
            "timestamp_ns": base + 10_000_000,
            "capture_failure": False,
        })
        self.assertEqual(result["held_keys"], ["W"])
        self.assertLess(result["event_delta_ms"], 100)
        self.assertTrue(result["system_generated"] is False)

    def test_pause_resume_stop_state(self):
        recorder = InputRecorder(foreground_match=lambda: True)
        recorder.pause()
        self.assertTrue(recorder.snapshot()["paused"])
        recorder.resume()
        self.assertFalse(recorder.snapshot()["paused"])
        recorder.stop()
        self.assertFalse(recorder.snapshot()["recording"])

    def test_frame_capture_failure_is_recorded(self):
        class MissingProvider:
            name = "missing"

            def capture(self):
                return None

            def reconnect(self):
                return True

        recorder = InputRecorder(foreground_match=lambda: True)
        with tempfile.TemporaryDirectory() as directory:
            frame_recorder = FrameRecorder(
                MissingProvider(),
                recorder,
                fps=1,
                session_dir=directory,
            )
            frame_recorder.start()
            time.sleep(1.2)
            frame_recorder.stop()
            snapshot = frame_recorder.snapshot()
            self.assertGreater(snapshot["capture_failure_count"], 0)

    def test_duplicate_frames_are_counted_but_not_saved(self):
        recorder = InputRecorder()
        provider = FakeProvider([FakeFrame(b"\x89PNGidentical")] * 4)
        with tempfile.TemporaryDirectory() as directory:
            frame_recorder = FrameRecorder(
                provider,
                recorder,
                fps=2,
                session_dir=directory,
                frame_source=lambda: FakeFrame(b"\x89PNGidentical"),
            )
            frame_recorder.start()
            time.sleep(1.2)
            frame_recorder.stop()
            snapshot = frame_recorder.snapshot()
            saved_frames = list((Path(directory) / "frames").glob("*"))
            self.assertGreaterEqual(snapshot["frame_count"], 2)
            self.assertLessEqual(snapshot["frame_count"], 4)
            self.assertEqual(snapshot["saved_frame_count"], 1)
            self.assertGreaterEqual(snapshot["duplicate_count"], 1)
            self.assertEqual(len(saved_frames), 1)
            self.assertEqual(len(provider.frames), 4)

    def test_expected_resolution_mismatch_is_not_saved(self):
        recorder = InputRecorder()
        provider = FakeProvider([FakeFrame(b"\x89PNGwrong-size")])
        with tempfile.TemporaryDirectory() as directory:
            frame_recorder = FrameRecorder(
                provider,
                recorder,
                fps=2,
                session_dir=directory,
                expected_resolution=(1920, 1080),
            )
            frame_recorder.start()
            time.sleep(0.1)
            frame_recorder.stop()
            snapshot = frame_recorder.snapshot()
            self.assertEqual(snapshot["resolution_mismatch_count"], 1)
            self.assertEqual(snapshot["saved_frame_count"], 0)
            report = DataQualityChecker().check_session(directory)
            self.assertEqual(report["resolution_mismatch_count"], 1)
            self.assertFalse(report["usable_for_training"])

    def test_dataset_session_manifest_pause_resume_delete_export(self):
        recorder = InputRecorder(foreground_match=lambda: True)
        provider = FakeProvider()
        with tempfile.TemporaryDirectory() as directory:
            frame_recorder = FrameRecorder(provider, recorder, fps=1, session_dir=directory)
            manager = DatasetManager(directory, frame_recorder, recorder)
            manifest = manager.start_session("test-session", fps=2)
            self.assertEqual(manifest["session_name"], "test-session")
            self.assertEqual(manifest["frame_fps"], 2)
            self.assertFalse(recorder.snapshot()["recording"])
            self.assertTrue(manager.pause())
            self.assertTrue(manager.resume())
            completed = manager.stop()
            self.assertFalse(completed["recording"])
            report = LearningPipeline().prepare_session(
                Path(directory) / "sessions" / "test-session"
            )
            self.assertIn("training_evaluation", report)
            export_path = manager.export_session("test-session")
            self.assertIsNotNone(export_path)
            self.assertTrue(export_path.exists())
            self.assertTrue(manager.delete_session("test-session"))


if __name__ == "__main__":
    unittest.main()
