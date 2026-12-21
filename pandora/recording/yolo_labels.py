from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path


CLASS_NAMES = ("boss_indicator", "boss", "post_boss_tower")


@dataclass(frozen=True)
class BoundingBox:
    class_id: int
    x1: int
    y1: int
    x2: int
    y2: int


def serialize_yolo_labels(
    boxes: list[BoundingBox],
    image_size: tuple[int, int],
) -> str:
    image_width, image_height = image_size
    if image_width <= 0 or image_height <= 0:
        raise ValueError("Image dimensions must be positive")

    lines = []
    for box in boxes:
        if not 0 <= box.class_id < len(CLASS_NAMES):
            raise ValueError(f"Unknown YOLO class id: {box.class_id}")
        if not (
            0 <= box.x1 < box.x2 <= image_width
            and 0 <= box.y1 < box.y2 <= image_height
        ):
            raise ValueError("Bounding box must be non-empty and inside the image")
        center_x = (box.x1 + box.x2) / (2 * image_width)
        center_y = (box.y1 + box.y2) / (2 * image_height)
        width = (box.x2 - box.x1) / image_width
        height = (box.y2 - box.y1) / image_height
        lines.append(
            f"{box.class_id} {center_x:.6f} {center_y:.6f} "
            f"{width:.6f} {height:.6f}"
        )
    return "\n".join(lines) + ("\n" if lines else "")


def parse_yolo_labels(
    contents: str,
    image_size: tuple[int, int],
) -> list[BoundingBox]:
    image_width, image_height = image_size
    if image_width <= 0 or image_height <= 0:
        raise ValueError("Image dimensions must be positive")

    boxes = []
    for line_number, line in enumerate(contents.splitlines(), start=1):
        values = line.split()
        if len(values) != 5:
            raise ValueError(f"Invalid YOLO label at line {line_number}")
        try:
            class_id = int(values[0])
            center_x, center_y, width, height = (float(value) for value in values[1:])
        except ValueError as exc:
            raise ValueError(f"Invalid YOLO label at line {line_number}") from exc
        if not 0 <= class_id < len(CLASS_NAMES):
            raise ValueError(f"Unknown YOLO class id at line {line_number}")
        if not all(math.isfinite(value) for value in (center_x, center_y, width, height)):
            raise ValueError(f"Non-finite YOLO coordinate at line {line_number}")
        if not (
            0 <= center_x <= 1
            and 0 <= center_y <= 1
            and 0 < width <= 1
            and 0 < height <= 1
            and center_x - width / 2 >= 0
            and center_x + width / 2 <= 1
            and center_y - height / 2 >= 0
            and center_y + height / 2 <= 1
        ):
            raise ValueError(f"YOLO box is outside the image at line {line_number}")

        x1 = round((center_x - width / 2) * image_width)
        y1 = round((center_y - height / 2) * image_height)
        x2 = round((center_x + width / 2) * image_width)
        y2 = round((center_y + height / 2) * image_height)
        boxes.append(BoundingBox(class_id, x1, y1, x2, y2))
    return boxes


def load_yolo_labels(
    session_dir: str | Path,
    image_name: str,
    image_size: tuple[int, int],
) -> list[BoundingBox]:
    label_path = Path(session_dir) / "labels" / f"{Path(image_name).stem}.txt"
    if not label_path.exists():
        return []
    return parse_yolo_labels(label_path.read_text(encoding="utf-8"), image_size)


def save_yolo_labels(
    session_dir: str | Path,
    image_name: str,
    boxes: list[BoundingBox],
    image_size: tuple[int, int],
) -> Path:
    safe_name = Path(image_name).name
    if not safe_name or Path(safe_name).stem in {"", ".", ".."}:
        raise ValueError("Image name is invalid")
    session_path = Path(session_dir)
    labels_dir = session_path / "labels"
    labels_dir.mkdir(parents=True, exist_ok=True)
    label_path = labels_dir / f"{Path(safe_name).stem}.txt"
    temporary_path = label_path.with_suffix(".txt.tmp")
    temporary_path.write_text(
        serialize_yolo_labels(boxes, image_size),
        encoding="utf-8",
    )
    temporary_path.replace(label_path)
    (session_path / "classes.txt").write_text(
        "\n".join(CLASS_NAMES) + "\n",
        encoding="utf-8",
    )
    return label_path
