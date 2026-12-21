from __future__ import annotations

import io
import time

from PIL import Image, ImageFilter, ImageStat

from .models import WorldSnapshot


class VisionAI:
    """Interface for character, map, mob, boss and obstacle recognition."""

    name = "Vision AI"

    def __init__(self):
        self.implemented = False
        self.last_snapshot: WorldSnapshot | None = None
        self.last_digest: str | None = None
        self.last_metrics: dict | None = None
        self.last_error: str | None = None

    def recognize(self, frame) -> WorldSnapshot:
        if frame is None:
            raise ValueError("A real captured frame is required")
        try:
            if getattr(frame, "image_format", None) == "rgb24":
                if frame.width is None or frame.height is None:
                    raise ValueError("RGB frame dimensions are required")
                image = Image.frombytes("RGB", (frame.width, frame.height), frame.data)
            else:
                image = Image.open(io.BytesIO(frame.data))
                if image.format not in {"PNG", "JPEG"}:
                    raise ValueError(f"Unsupported frame image format: {image.format}")
            image.load()

            width, height = image.size
            grayscale = image.convert("L").resize((160, 90), Image.Resampling.BILINEAR)
            stat = ImageStat.Stat(grayscale)
            edges = grayscale.filter(ImageFilter.FIND_EDGES)
            edge_stat = ImageStat.Stat(edges)
            mean_brightness = float(stat.mean[0])
            brightness_stddev = float(stat.stddev[0])
            edge_density = float(edge_stat.mean[0]) / 255.0
            digest = getattr(frame, "digest", None)

            motion_score = None
            if self.last_digest is not None and digest is not None:
                try:
                    from PIL import ImageChops

                    previous = getattr(self, "_last_grayscale", None)
                    if previous is not None:
                        diff = ImageChops.difference(previous, grayscale)
                        motion_score = float(ImageStat.Stat(diff).mean[0]) / 255.0
                except Exception:
                    motion_score = None

            self._last_grayscale = grayscale.copy()
            self.last_digest = digest
            self.last_metrics = {
                "resolution": f"{width}x{height}",
                "mean_brightness": round(mean_brightness, 4),
                "brightness_stddev": round(brightness_stddev, 4),
                "edge_density": round(edge_density, 4),
                "motion_score": None if motion_score is None else round(motion_score, 4),
            }
            self.last_error = None
            snapshot = WorldSnapshot(
                timestamp=getattr(frame, "timestamp", time.time()),
                position=None,
                objects=(),
                map_id="OBSERVED_FRAME",
                blocked=bool(motion_score is not None and motion_score < 0.002),
            )
            self.implemented = True
            self.last_snapshot = snapshot
            return snapshot
        except Exception as exc:
            self.implemented = False
            self.last_error = f"{type(exc).__name__}: {exc}"
            raise

    def status(self) -> dict:
        return {
            "name": self.name,
            "status": "ACTIVE" if self.last_snapshot is not None else "WAITING_FOR_REAL_FRAME",
            "implemented": True,
            "last_update": None if self.last_snapshot is None else self.last_snapshot.timestamp,
            "metrics": dict(self.last_metrics) if self.last_metrics is not None else None,
            "error": self.last_error,
        }
