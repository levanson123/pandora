from __future__ import annotations

import io
import time

import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageStat

from .models import Position, WorldObject, WorldSnapshot


class VisionAI:
    """Real-frame OpenCV observation for player/minimap/marker detection."""

    name = "Vision AI"

    def __init__(self):
        self.implemented = False
        self.last_snapshot: WorldSnapshot | None = None
        self.last_digest: str | None = None
        self.last_metrics: dict | None = None
        self.last_error: str | None = None
        self.last_detections: tuple[WorldObject, ...] = ()
        self.last_debug_frame: np.ndarray | None = None
        self.track_status = "IDLE"
        self.track_confidence = 0.0
        self.track_position: tuple[float, float] | None = None
        self.track_last_seen_ns = 0
        self.track_confirmed_frames = 0
        self.track_lost_frames = 0

    def _update_minimap_track(
        self,
        candidates: list[tuple[int, tuple[int, int, int, int]]],
        minimap_bbox: tuple[int, int, int, int],
    ) -> WorldObject | None:
        mx, my, mw, mh = minimap_bbox
        now_ns = time.monotonic_ns()
        viable = []
        for area, (rx, ry, rw, rh) in candidates:
            if 20 <= rw <= 90 and 20 <= rh <= 90:
                aspect = rw / float(rh)
                if 0.55 <= aspect <= 1.8:
                    viable.append((area, (rx, ry, rw, rh)))

        chosen = None
        if viable:
            if self.track_position is not None:
                nearby = []
                for area, (rx, ry, rw, rh) in viable:
                    cx = mx + rx + rw / 2.0
                    cy = my + ry + rh / 2.0
                    distance = (
                        (cx - self.track_position[0]) ** 2
                        + (cy - self.track_position[1]) ** 2
                    ) ** 0.5
                    if distance <= 70.0:
                        nearby.append((distance, area, (rx, ry, rw, rh), (cx, cy)))
                if nearby:
                    _, area, (rx, ry, rw, rh), (cx, cy) = min(
                        nearby,
                        key=lambda item: item[0],
                    )
                    chosen = (area, (rx, ry, rw, rh), (cx, cy))
            if chosen is None:
                area, (rx, ry, rw, rh) = max(
                    viable,
                    key=lambda item: item[0],
                )
                cx = mx + rx + rw / 2.0
                cy = my + ry + rh / 2.0
                chosen = (area, (rx, ry, rw, rh), (cx, cy))

        if chosen is None:
            self.track_lost_frames += 1
            if self.track_lost_frames >= 2:
                self.track_status = "LOST"
                self.track_confidence = 0.0
            return None

        area, (rx, ry, rw, rh), (cx, cy) = chosen
        age = now_ns - self.track_last_seen_ns
        if age > 2_000_000_000:
            self.track_confirmed_frames = 0
        self.track_confirmed_frames += 1
        self.track_lost_frames = 0
        self.track_last_seen_ns = now_ns
        self.track_position = (cx, cy)
        self.track_status = (
            "TRACKING" if self.track_confirmed_frames >= 2 else "ACQUIRING"
        )
        confidence = min(
            0.95,
            0.55
            + area / 5000.0
            + min(0.15, (self.track_confirmed_frames - 1) * 0.05),
        )
        self.track_confidence = round(confidence, 3)
        return WorldObject(
            kind="player_minimap",
            position=Position(cx, cy),
            confidence=self.track_confidence,
            track_id="minimap-player-1",
            bbox=(mx + rx, my + ry, rw, rh),
        )

    @staticmethod
    def _color_components(mask: np.ndarray, minimum_area: int = 20):
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        components = []
        for index in range(1, count):
            x, y, width, height, area = stats[index]
            if int(area) >= minimum_area:
                components.append((int(area), (int(x), int(y), int(width), int(height))))
        return sorted(components, key=lambda item: item[0], reverse=True)

    def _detect_minimap(self, bgr: np.ndarray) -> tuple[WorldObject | None, tuple[int, int, int, int] | None]:
        height, width = bgr.shape[:2]
        x1 = int(width * 0.78)
        y1 = int(height * 0.055)
        x2 = int(width * 0.96)
        y2 = int(height * 0.245)
        roi = bgr[y1:y2, x1:x2]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, (35, 60, 45), (95, 255, 255))
        blue = cv2.inRange(hsv, (100, 60, 50), (140, 255, 255))
        green_count = cv2.countNonZero(green)
        blue_count = cv2.countNonZero(blue)
        validation = green_count + blue_count
        if green_count < int((x2 - x1) * (y2 - y1) * 0.035):
            return None, None
        if validation < int((x2 - x1) * (y2 - y1) * 0.12):
            return None, None
        bbox = (x1, y1, x2 - x1, y2 - y1)
        detected = WorldObject(
            kind="minimap",
            position=Position((x1 + x2) / 2.0, (y1 + y2) / 2.0),
            confidence=0.82,
            bbox=bbox,
        )
        return detected, bbox

    def _detect_minimap_player(
        self,
        bgr: np.ndarray,
        minimap_bbox: tuple[int, int, int, int],
    ) -> WorldObject | None:
        x, y, width, height = minimap_bbox
        roi = bgr[y:y + height, x:x + width]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        cyan = cv2.inRange(hsv, (78, 50, 50), (105, 255, 255))
        components = self._color_components(cyan, minimum_area=200)
        return self._update_minimap_track(components, (x, y, width, height))

    def _detect_scene_player(self, bgr: np.ndarray) -> WorldObject | None:
        height, width = bgr.shape[:2]
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        cyan = cv2.inRange(hsv, (78, 50, 50), (105, 255, 255))
        components = self._color_components(cyan, minimum_area=250)
        candidates = []
        for area, (x, y, bw, bh) in components:
            if y < height * 0.28 or y > height * 0.72:
                continue
            if bw < 12 or bh < 12 or bw > 120 or bh > 120:
                continue
            aspect = bw / float(bh)
            if not 0.35 <= aspect <= 2.2:
                continue
            cx = x + bw / 2.0
            cy = y + bh / 2.0
            center_score = 1.0 - min(1.0, abs(cx - width * 0.5) / (width * 0.5))
            lower_score = max(0.0, 1.0 - abs(cy - height * 0.55) / (height * 0.35))
            area_score = min(1.0, area / 900.0)
            score = 0.45 * center_score + 0.35 * lower_score + 0.20 * area_score
            candidates.append((score, area, (x, y, bw, bh), (cx, cy)))
        if not candidates:
            return None
        score, _, bbox, (cx, cy) = max(candidates, key=lambda item: item[0])
        if score < 0.48:
            return None
        return WorldObject(
            kind="player_scene_candidate",
            position=Position(cx, cy),
            confidence=round(min(0.85, score), 3),
            bbox=bbox,
        )

    def _detect_game_markers(self, bgr: np.ndarray) -> list[WorldObject]:
        height, width = bgr.shape[:2]
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        red1 = cv2.inRange(hsv, (0, 100, 100), (10, 255, 255))
        red2 = cv2.inRange(hsv, (170, 100, 100), (180, 255, 255))
        red = cv2.bitwise_or(red1, red2)
        detections = []
        for area, (x, y, bw, bh) in self._color_components(red, minimum_area=180):
            if bw > 120 or bh > 120 or y < 80:
                continue
            confidence = min(0.72, 0.52 + area / 5000.0)
            detections.append(WorldObject(
                kind="relevant_marker_candidate",
                position=Position(x + bw / 2.0, y + bh / 2.0),
                confidence=round(confidence, 3),
                bbox=(x, y, bw, bh),
            ))
            if len(detections) >= 8:
                break
        return detections

    def render_debug(self, bgr: np.ndarray) -> np.ndarray:
        debug = bgr.copy()
        for obj in self.last_detections:
            if obj.bbox is None:
                continue
            x, y, width, height = obj.bbox
            color = (0, 255, 255) if "player" in obj.kind else (0, 200, 255)
            cv2.rectangle(debug, (x, y), (x + width, y + height), color, 2)
            label = f"{obj.kind} {obj.confidence:.2f}"
            cv2.putText(
                debug,
                label,
                (x, max(20, y - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                2,
                cv2.LINE_AA,
            )
        cv2.putText(
            debug,
            "PANDORA VISION DEBUG - real detections only",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return debug

    def recognize(self, frame) -> WorldSnapshot:
        if frame is None:
            raise ValueError("A real captured frame is required")
        try:
            if getattr(frame, "image_format", None) == "rgb24":
                if frame.width is None or frame.height is None:
                    raise ValueError("RGB frame dimensions are required")
                image = Image.frombytes("RGB", (frame.width, frame.height), frame.data)
                bgr = cv2.cvtColor(
                    np.asarray(image.convert("RGB"), dtype=np.uint8),
                    cv2.COLOR_RGB2BGR,
                )
            else:
                image = Image.open(io.BytesIO(frame.data))
                if image.format not in {"PNG", "JPEG"}:
                    raise ValueError(f"Unsupported frame image format: {image.format}")
                bgr = cv2.cvtColor(
                    np.asarray(image.convert("RGB"), dtype=np.uint8),
                    cv2.COLOR_RGB2BGR,
                )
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
            minimap, minimap_bbox = self._detect_minimap(bgr)
            detections = []
            if minimap is not None:
                detections.append(minimap)
            if minimap_bbox is not None:
                minimap_player = self._detect_minimap_player(bgr, minimap_bbox)
                if minimap_player is not None:
                    detections.append(minimap_player)
            else:
                self.track_lost_frames += 1
                if self.track_lost_frames >= 2:
                    self.track_status = "LOST"
                    self.track_confidence = 0.0
            scene_player = self._detect_scene_player(bgr)
            if scene_player is not None:
                detections.append(scene_player)
            detections.extend(self._detect_game_markers(bgr))
            self.last_detections = tuple(detections)
            self.last_debug_frame = self.render_debug(bgr)
            self.last_error = None
            player = next(
                (obj for obj in detections if obj.kind == "player_minimap"),
                next(
                    (obj for obj in detections if obj.kind == "player_scene_candidate"),
                    None,
                ),
            )
            snapshot = WorldSnapshot(
                timestamp=getattr(frame, "timestamp", time.time()),
                position=None if player is None else player.position,
                objects=tuple(detections),
                map_id="MINIMAP_DETECTED" if minimap is not None else None,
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
            "detections": [
                {
                    "kind": obj.kind,
                    "position": {"x": obj.position.x, "y": obj.position.y},
                    "confidence": obj.confidence,
                    "bbox": obj.bbox,
                }
                for obj in self.last_detections
            ],
            "minimap_tracking": {
                "status": self.track_status,
                "confidence": self.track_confidence,
                "position": (
                    {"x": self.track_position[0], "y": self.track_position[1]}
                    if self.track_position is not None
                    else None
                ),
                "confirmed_frames": self.track_confirmed_frames,
                "lost_frames": self.track_lost_frames,
                "track_id": "minimap-player-1",
            },
            "obstacle_detection": "NOT_IMPLEMENTED",
            "map_boundary_detection": "MINIMAP_BOUNDS_ONLY",
        }
