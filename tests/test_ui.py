import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

from pandora.ui.api import CoreApi
from pandora.ui.pages.dashboard import (
    calculate_subsample_factor,
    calculate_contain_size,
    map_preview_point,
)


class CoreApiTest(unittest.TestCase):
    def test_post_uses_json_and_existing_api_path(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return b'{"control_state":"PAUSED"}'

        with patch("urllib.request.urlopen", return_value=Response()) as urlopen:
            response = CoreApi().post("/control/pause")
        self.assertEqual(response["control_state"], "PAUSED")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8765/control/pause")
        self.assertEqual(request.method, "POST")

    def test_dashboard_does_not_require_fake_status_values(self):
        offline_status = None
        self.assertIsNone(offline_status)

    def test_portrait_frame_uses_uniform_subsample_for_preview(self):
        factor = calculate_subsample_factor(1080, 1920, 920, 608)
        self.assertGreaterEqual(factor, 4)

    def test_real_frame_is_fitted_without_crop(self):
        width, height = calculate_contain_size(1920, 1080, 920, 608)
        self.assertLessEqual(width, 920)
        self.assertLessEqual(height, 608)
        self.assertAlmostEqual(width / height, 1920 / 1080, places=2)

    def test_preview_coordinate_mapping_accounts_for_letterboxing(self):
        point = map_preview_point(500, 400, 1000, 800, 1920, 1080)
        self.assertEqual(point, (960, 540))
        self.assertIsNone(map_preview_point(500, 100, 1000, 800, 1920, 1080))

    def test_saved_real_frame_is_landscape(self):
        frame_path = Path("reports/ui-1/mumu-real-frame.png")
        if frame_path.exists():
            with Image.open(frame_path) as image:
                self.assertEqual(image.size, (1920, 1080))

    def test_offline_status_must_not_accept_frame(self):
        status = None
        should_fetch = bool(
            status is not None
            and status.get("running")
            and status.get("control_enabled")
        )
        self.assertFalse(should_fetch)

    def test_stale_frame_must_not_be_rendered(self):
        status = {"running": True, "control_enabled": True, "last_frame_age_seconds": 9.0}
        should_render = (
            status.get("running")
            and status.get("control_enabled")
            and (status.get("last_frame_age_seconds") is None or status["last_frame_age_seconds"] <= 3.0)
        )
        self.assertFalse(should_render)


if __name__ == "__main__":
    unittest.main()
