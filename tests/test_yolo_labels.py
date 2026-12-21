import tempfile
import unittest
from pathlib import Path

from pandora.recording.yolo_labels import (
    CLASS_NAMES,
    BoundingBox,
    load_yolo_labels,
    parse_yolo_labels,
    save_yolo_labels,
    serialize_yolo_labels,
)


class YoloLabelsTest(unittest.TestCase):
    def test_pixel_box_serializes_to_normalized_yolo_and_round_trips(self):
        box = BoundingBox(2, 100, 200, 500, 600)
        contents = serialize_yolo_labels([box], (1920, 1080))
        self.assertEqual(contents, "2 0.156250 0.370370 0.208333 0.370370\n")
        restored = parse_yolo_labels(contents, (1920, 1080))
        self.assertEqual(restored[0].class_id, box.class_id)
        self.assertAlmostEqual(restored[0].x1, box.x1, delta=1)
        self.assertAlmostEqual(restored[0].y1, box.y1, delta=1)
        self.assertAlmostEqual(restored[0].x2, box.x2, delta=1)
        self.assertAlmostEqual(restored[0].y2, box.y2, delta=1)

    def test_invalid_box_and_class_are_rejected(self):
        with self.assertRaises(ValueError):
            serialize_yolo_labels([BoundingBox(0, 20, 20, 10, 10)], (100, 100))
        with self.assertRaises(ValueError):
            serialize_yolo_labels([BoundingBox(len(CLASS_NAMES), 0, 0, 5, 5)], (100, 100))
        with self.assertRaises(ValueError):
            parse_yolo_labels("1 0.5 0.5 2.0 0.5", (100, 100))

    def test_labels_save_and_load_by_image_stem(self):
        with tempfile.TemporaryDirectory() as directory:
            image_dir = Path(directory) / "frames"
            image_dir.mkdir()
            label_path = save_yolo_labels(
                directory,
                "frame-0001.png",
                [BoundingBox(2, 10, 20, 30, 60)],
                (100, 100),
            )
            self.assertEqual(label_path, Path(directory) / "labels" / "frame-0001.txt")
            self.assertEqual(
                load_yolo_labels(directory, "frame-0001.png", (100, 100)),
                [BoundingBox(2, 10, 20, 30, 60)],
            )
            self.assertEqual(
                (Path(directory) / "classes.txt").read_text(encoding="utf-8").splitlines(),
                list(CLASS_NAMES),
            )
            self.assertEqual(
                list(CLASS_NAMES),
                ["boss_indicator", "boss", "post_boss_tower"],
            )


if __name__ == "__main__":
    unittest.main()
