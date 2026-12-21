import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from io import BytesIO

from PIL import Image

from pandora.capture import AdbCapture, Frame
from pandora.ai.input_controller import InputController
from pandora.ai.learning import LearningEngine
from pandora.ai.movement import MovementPlanner
from pandora.ai.strategy import StrategyPlanner
from pandora.ai.vision import VisionAI
from pandora.ai.world_state import WorldState
from pandora.ai.models import Position, WorldSnapshot


class FakeAdbCapture:
    def __init__(self):
        self.taps = []
        self.swipes = []
        self.cancelled_swipes = 0

    def send_tap(self, x, y):
        self.taps.append((x, y))
        return True

    def send_swipe(self, x1, y1, x2, y2, duration_ms, cancelled):
        self.swipes.append((x1, y1, x2, y2, duration_ms))
        return not cancelled.is_set()

    def cancel_swipe(self):
        self.cancelled_swipes += 1
        return True


class AiArchitectureTest(unittest.TestCase):
    def test_emergency_stop_blocks_input(self):
        adb = FakeAdbCapture()
        controller = InputController(adb)
        self.assertTrue(controller.tap(10, 20))
        controller.emergency_stop()
        self.assertFalse(controller.tap(30, 40))
        self.assertEqual(adb.taps, [(10, 20)])

    def test_emergency_stop_cancels_and_blocks_swipes(self):
        adb = FakeAdbCapture()
        controller = InputController(adb)
        self.assertTrue(controller.swipe(1, 2, 3, 4, 250))

        self.assertTrue(controller.emergency_stop())

        self.assertEqual(adb.cancelled_swipes, 1)
        self.assertFalse(controller.swipe(1, 2, 3, 4, 250))
        self.assertEqual(len(adb.swipes), 1)

    def test_adb_swipe_uses_bounded_explicit_gesture(self):
        process = Mock()
        process.returncode = 0
        provider = AdbCapture("127.0.0.1:16384", "adb.exe")
        with patch("pandora.capture.subprocess.Popen", return_value=process) as popen:
            self.assertTrue(provider.send_swipe(1, 2, 3, 4, 250))

        command = popen.call_args.args[0]
        self.assertEqual(
            command,
            [
                "adb.exe", "-s", "127.0.0.1:16384", "shell", "input", "swipe",
                "1", "2", "3", "4", "250",
            ],
        )
        process.communicate.assert_called_once_with(timeout=5.25)

    def test_movement_planner_returns_navigation_only(self):
        world = WorldState()
        world.update(WorldSnapshot(timestamp=time.time(), position=Position(1, 2)))
        plan = MovementPlanner(world).plan_route(Position(20, 30))
        self.assertEqual(len(plan.route), 2)
        self.assertFalse(any(action.kind in {"skill", "combo", "attack"} for action in plan.actions))

    def test_strategy_planner_does_not_plan_combat(self):
        world = WorldState()
        plan = StrategyPlanner(world).choose_farm_strategy(["zone-a"], "mob")
        self.assertEqual(plan.area_id, "zone-a")
        self.assertFalse(hasattr(plan, "combat_action"))

    def test_vision_waits_for_real_frame(self):
        status = VisionAI().status()
        self.assertEqual(status["status"], "WAITING_FOR_REAL_FRAME")

    def test_vision_analyzes_real_png_frame(self):
        output = BytesIO()
        Image.new("RGB", (1920, 1080), (32, 96, 160)).save(output, format="PNG")
        frame = Frame(
            output.getvalue(),
            "adb",
            time.time(),
            image_format="png",
        )
        snapshot = VisionAI().recognize(frame)
        self.assertIsNone(snapshot.map_id)
        self.assertEqual(len(snapshot.objects), 0)

    def test_vision_detects_minimap_and_markers_in_real_mumu_frame(self):
        from PIL import Image as PillowImage

        fixture = Path("tests/fixtures/real-mumu-frame.png")
        self.assertTrue(fixture.is_file())
        with PillowImage.open(fixture) as image:
            frame_data = fixture.read_bytes()
            size = image.size
        frame = Frame(
            frame_data,
            "adb",
            time.time(),
            image_format="png",
        )
        snapshot = VisionAI().recognize(frame)
        kinds = {obj.kind: obj for obj in snapshot.objects}
        self.assertEqual(size, (1920, 1080))
        self.assertIn("minimap", kinds)
        self.assertGreaterEqual(kinds["minimap"].confidence, 0.8)
        self.assertTrue(
            "player_minimap" in kinds
            or "player_scene_candidate" in kinds
        )

    def test_minimap_track_uses_temporal_nearby_candidate_and_lost_state(self):
        vision = VisionAI()
        bbox = (1497, 59, 346, 205)
        first = vision._update_minimap_track(
            [(700, (100, 100, 40, 40))],
            bbox,
        )
        self.assertIsNotNone(first)
        self.assertEqual(first.track_id, "minimap-player-1")
        second = vision._update_minimap_track(
            [(700, (102, 102, 40, 40))],
            bbox,
        )
        self.assertIsNotNone(second)
        self.assertEqual(vision.track_status, "TRACKING")
        lost = vision._update_minimap_track([], bbox)
        lost = vision._update_minimap_track([], bbox)
        self.assertIsNone(lost)
        self.assertEqual(vision.track_status, "LOST")

    def test_learning_engine_persists_real_observations(self):
        with TemporaryDirectory() as directory:
            engine = LearningEngine(str(Path(directory) / "learning.json"))
            engine.record_route("north-route", 30.0, 4.0, "observed-success")
            data = engine.status()
            self.assertEqual(data["route_count"], 1)


if __name__ == "__main__":
    unittest.main()
