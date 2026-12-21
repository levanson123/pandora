from __future__ import annotations

import json
import base64
import ctypes
import os
import signal
import threading
import time
import cv2
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .capture import AdbCapture, ScrcpyServerCapture, WindowsWindowCapture
from .discovery import (
    discover_adb,
    adb_version,
    detect_mumu_instances,
    detect_adb_devices,
    discover_adb_ports,
    select_mumu_device,
    load_config,
    save_config,
)
from .monitor import CaptureMonitor
from .ai import (
    InputController,
    LearningEngine,
    MovementPlanner,
    StrategyPlanner,
    VisionAI,
    WorldState,
)
from .recording import (
    InputRecorder,
    FrameRecorder,
    DatasetManager,
    DataQualityChecker,
    LearningPipeline,
    MapJourneyRecorder,
)


class PandoraCore:
    def __init__(self, host: str, port: int, provider_name: str = "adb", device: str | None = None):
        self.host = host
        self.port = port
        self.provider_name = provider_name
        provider = self._make_capture_provider(provider_name, device)
        self.adb_provider = self._adb_provider_for(provider)
        self.monitor = CaptureMonitor(provider)
        self.started_at = time.time()
        self.stop_requested = False
        self.pid_file = Path("pandora-core.pid")
        self.server = None
        self._device_cache = []
        self._resolution_cache = None
        if self.adb_provider is not None:
            self._device_cache = detect_adb_devices(self.adb_provider.adb_path) if self.adb_provider.adb_path else []
            self._resolution_cache = self.adb_provider.get_resolution()
        self._mumu_cache = detect_mumu_instances()
        self._adb_version_cache = adb_version(self.adb_provider.adb_path) if self.adb_provider else None
        self.control_state = "STOPPED"
        self.world_state = WorldState()
        self.vision = VisionAI()
        self.movement = MovementPlanner(self.world_state)
        self.strategy = StrategyPlanner(self.world_state)
        self.learning = LearningEngine()
        self.input_controller = InputController(self.adb_provider)
        config = load_config()
        fps = int(config.get("capture_fps", 2))
        if fps not in (1, 2, 5, 10):
            fps = 2
        normal_attack_keys = tuple(config.get("normal_attack_keys", []))
        mouse_buttons = tuple(config.get("mouse_buttons", []))
        self.input_recorder = InputRecorder(
            keys=("W", "A", "S", "D"),
            attack_keys=normal_attack_keys,
            mouse_buttons=mouse_buttons,
            foreground_match=self._is_foreground_mumu,
        )
        synchronizer = None
        self.frame_recorder = FrameRecorder(
            provider,
            self.input_recorder,
            fps=fps,
            frame_source=lambda: self.monitor.latest_frame(max_age_seconds=3.0),
            expected_resolution=(1920, 1080),
        )
        self.dataset_manager = DatasetManager(
            frame_recorder=self.frame_recorder,
            input_recorder=self.input_recorder,
        )
        self.quality_checker = DataQualityChecker()
        self.learning_pipeline = LearningPipeline()
        self.map_recorder = MapJourneyRecorder()
        self.pipeline_metrics = {}
        self._ai_thread = None
        self._ai_stop = threading.Event()
        self._navigation_plan = None

    @staticmethod
    def _make_capture_provider(provider_name: str, device: str | None):
        if provider_name == "windows":
            return WindowsWindowCapture()
        if provider_name not in {"adb", "scrcpy"}:
            raise ValueError(f"Unknown capture provider: {provider_name}")
        config = load_config()
        adb_path = config.get("adb_path") or discover_adb()
        selected_device = device or config.get("device")
        if not selected_device and adb_path:
            selected_device = select_mumu_device(adb_path)
        if provider_name == "scrcpy":
            return ScrcpyServerCapture(selected_device, adb_path)
        return AdbCapture(selected_device, adb_path)

    @staticmethod
    def _adb_provider_for(provider):
        if isinstance(provider, AdbCapture):
            return provider
        return getattr(provider, "adb_fallback", None)

    def _is_foreground_mumu(self) -> bool:
        if os.name != "nt":
            return False
        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            title = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, title, length + 1)
            lowered = title.value.lower()
            return "mumu" in lowered or "nox" in lowered
        except Exception:
            return False

    def status(self) -> dict:
        status = self.monitor.snapshot()
        config = load_config()
        adb_path = getattr(self.monitor.provider, "adb_path", None) or discover_adb()
        devices = detect_adb_devices(adb_path) if adb_path else []
        mumu_instances = detect_mumu_instances()
        resolution = self.adb_provider.get_resolution() if self.adb_provider else None
        self._device_cache = devices
        self._mumu_cache = mumu_instances
        self._resolution_cache = resolution
        recording_status = {
            "status": self.dataset_manager.status_text,
            "active_session": (
                str(self.dataset_manager.active_session)
                if self.dataset_manager.active_session is not None
                else None
            ),
            "input": self.input_recorder.snapshot(),
            "frames": self.frame_recorder.snapshot(),
        }
        if self.dataset_manager.active_session is not None:
            manifest_path = self.dataset_manager.active_session / "manifest.json"
            if manifest_path.exists():
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    started_ns = manifest.get("started_monotonic_ns")
                    if started_ns is not None:
                        recording_status["session_duration_seconds"] = max(
                            0.0,
                            (time.monotonic_ns() - started_ns) / 1_000_000_000.0,
                        )
                except (json.JSONDecodeError, OSError):
                    pass
        status.update({
            "pid": os.getpid(),
            "started_at": self.started_at,
            "uptime_seconds": time.time() - self.started_at,
            "stop_requested": self.stop_requested,
            "adb_path": adb_path,
            "adb_version": self._adb_version_cache,
            "adb_port": config.get("adb_port"),
            "mumu_instances": self._mumu_cache,
            "devices": devices,
            "device_status": (
                next(
                    (
                        item["status"] for item in devices
                        if item["serial"] == getattr(self.adb_provider, "device", None)
                    ),
                    devices[0]["status"] if devices else "disconnected",
                )
            ),
            "screen_resolution": status.get("frame_resolution") or resolution,
            "device_resolution": resolution,
            "control_state": self.control_state,
            "ai_modules": {
                "vision": self.vision.status(),
                "world_state": self.world_state.status(),
                "movement_planner": self.movement.status(),
                "strategy_planner": self.strategy.status(),
                "learning_engine": self.learning.status(),
                "input_controller": self.input_controller.status(),
            },
            "recording": recording_status,
            "map_recording": self.map_recorder.snapshot(),
            "pipeline_metrics": dict(self.pipeline_metrics),
            "navigation": (
                {
                    "route": [
                        {"x": position.x, "y": position.y, "map_id": position.map_id}
                        for position in self._navigation_plan.route
                    ],
                    "actions": [
                        {
                            "kind": action.kind,
                            "target": {"x": action.target.x, "y": action.target.y},
                            "reason": action.reason,
                        }
                        for action in self._navigation_plan.actions
                    ],
                    "estimated_seconds": self._navigation_plan.estimated_seconds,
                }
                if self._navigation_plan is not None
                else None
            ),
            "manual_action_points": config.get(
                "manual_action_points",
                {"attack": None, "skill": None},
            ),
        })
        return status

    def _ai_loop(self) -> None:
        last_digest = None
        while not self._ai_stop.is_set() and self.monitor.running:
            frame = self.monitor.latest_frame(max_age_seconds=3.0)
            if frame is not None and frame.digest != last_digest:
                last_digest = frame.digest
                try:
                    snapshot = self.vision.recognize(frame)
                    self.world_state.update(snapshot)
                    vision_status = self.vision.status()
                    self.map_recorder.ensure_auto_session(vision_status, hz=3)
                    self.map_recorder.record(frame, vision_status)
                    config = load_config()
                    destination = config.get("navigation_destination")
                    if (
                        isinstance(destination, dict)
                        and isinstance(destination.get("x"), (int, float))
                        and isinstance(destination.get("y"), (int, float))
                    ):
                        from .ai.models import Position

                        self._navigation_plan = self.movement.plan_route(
                            Position(
                                float(destination["x"]),
                                float(destination["y"]),
                            )
                        )
                    else:
                        self._navigation_plan = None
                except Exception as exc:
                    self.vision.last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.5)

    def start(self):
        self.pid_file.write_text(str(os.getpid()), encoding="utf-8")
        config = load_config()
        if config.get("adb_port") and self.adb_provider is not None:
            from .discovery import connect_device
            connect_device(
                config.get("adb_path") or discover_adb() or "",
                int(config["adb_port"]),
            )
        self.monitor.start()
        self._ai_stop.clear()
        self._ai_thread = threading.Thread(
            target=self._ai_loop,
            name="pandora-ai-observation",
            daemon=True,
        )
        self._ai_thread.start()
        core = self

        class Handler(BaseHTTPRequestHandler):
            def send_json(self, code: int, payload: dict):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/status":
                    self.send_json(200, core.status())
                elif self.path == "/vision/status":
                    self.send_json(200, core.vision.status())
                elif self.path == "/map/status":
                    self.send_json(200, core.map_recorder.snapshot())
                elif self.path == "/map/sessions":
                    self.send_json(200, {"sessions": core.map_recorder.list_sessions()})
                elif self.path == "/recording/status":
                    self.send_json(200, core.status()["recording"])
                elif self.path == "/sessions":
                    self.send_json(200, {"sessions": core.dataset_manager.list_sessions()})
                elif self.path == "/health":
                    status = core.status()
                    self.send_json(200 if status["control_enabled"] else 503, status)
                elif self.path == "/frame":
                    frame = core.monitor.last_frame
                    if frame is None:
                        self.send_json(503, {"error": "No captured frame"})
                    else:
                        self.send_json(200, {
                            "timestamp": frame.timestamp,
                            "digest": frame.digest,
                            "provider": frame.provider,
                            "png_base64": base64.b64encode(frame.to_png_bytes()).decode("ascii"),
                        })
                elif self.path == "/frame/debug":
                    frame = core.monitor.last_frame
                    if frame is None:
                        self.send_json(503, {"error": "No captured frame"})
                    elif core.vision.last_debug_frame is None:
                        self.send_json(503, {"error": "No Vision debug frame"})
                    else:
                        encoded = cv2.imencode(
                            ".png",
                            core.vision.last_debug_frame,
                        )[1].tobytes()
                        self.send_json(200, {
                            "timestamp": frame.timestamp,
                            "digest": frame.digest,
                            "vision": core.vision.status(),
                            "png_base64": base64.b64encode(encoded).decode("ascii"),
                        })
                else:
                    self.send_json(404, {"error": "Not found"})

            def do_POST(self):
                if self.path == "/stop":
                    core.stop_requested = True
                    core.control_state = "STOPPED"
                    core.input_controller.emergency_stop()
                    core._ai_stop.set()
                    core.map_recorder.stop()
                    core.monitor.stop()
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    self.send_json(200, {"stopped": True, "pid": os.getpid()})
                elif self.path == "/metrics/pipeline":
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                    core.pipeline_metrics.update(payload)
                    core.pipeline_metrics["updated_monotonic_ns"] = time.monotonic_ns()
                    self.send_json(200, {"recorded": True})
                elif self.path in {"/map/start", "/map/stop"}:
                    if self.path == "/map/start":
                        status = core.status()
                        if (
                            status["device_status"] != "device"
                            or not status["running"]
                            or not status["control_enabled"]
                            or status.get("last_frame_age_seconds") is None
                            or status["last_frame_age_seconds"] > 3.0
                        ):
                            self.send_json(409, {
                                "started": False,
                                "error": "Map recording requires a connected device and fresh frame",
                            })
                            return
                        length = int(self.headers.get("Content-Length", "0"))
                        payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                        try:
                            manifest = core.map_recorder.start(
                                payload.get("name"),
                                payload.get("hz", 3),
                            )
                            core.map_recorder.auto_mode = False
                            self.send_json(200, {"started": True, "manifest": manifest})
                        except (RuntimeError, ValueError) as exc:
                            self.send_json(409, {"started": False, "error": str(exc)})
                    else:
                        manifest = core.map_recorder.stop()
                        if manifest is None:
                            self.send_json(409, {"stopped": False, "error": "No active map recording session"})
                        else:
                            self.send_json(200, {"stopped": True, "manifest": manifest})
                elif self.path.startswith("/map/sessions/") and self.path.endswith("/export"):
                    session_name = unquote(
                        self.path[len("/map/sessions/"):-len("/export")]
                    )
                    export_path = core.map_recorder.export_session(session_name)
                    if export_path is None:
                        self.send_json(404, {"error": "Map session not found"})
                    else:
                        self.send_json(200, {"exported": True, "path": str(export_path)})
                elif self.path in {
                    "/control/start",
                    "/control/pause",
                    "/control/resume",
                    "/control/manual",
                    "/control/emergency-stop",
                    "/control/release-emergency",
                }:
                    if self.path == "/control/start":
                        if core.input_controller.is_emergency_stopped():
                            core.control_state = "EMERGENCY_STOPPED"
                            self.send_json(409, {
                                "control_state": core.control_state,
                                "error": "Release Emergency Stop before starting",
                            })
                            return
                        if core.status()["device_status"] != "device":
                            core.control_state = "DISCONNECTED"
                            self.send_json(409, {"control_state": core.control_state, "error": "No device in state device"})
                            return
                        core.control_state = "RUNNING"
                    elif self.path == "/control/pause":
                        core.control_state = "PAUSED"
                    elif self.path == "/control/resume":
                        if core.input_controller.is_emergency_stopped():
                            core.control_state = "EMERGENCY_STOPPED"
                            self.send_json(409, {"control_state": core.control_state, "error": "Emergency stop is active"})
                            return
                        core.control_state = "RUNNING"
                    elif self.path == "/control/manual":
                        if core.input_controller.is_emergency_stopped():
                            core.control_state = "EMERGENCY_STOPPED"
                            self.send_json(409, {
                                "control_state": core.control_state,
                                "error": "Release Emergency Stop before entering manual mode",
                            })
                            return
                        status = core.status()
                        age = status.get("last_frame_age_seconds")
                        if (
                            status["device_status"] != "device"
                            or not status["control_enabled"]
                            or age is None
                            or age > 3.0
                        ):
                            self.send_json(409, {
                                "control_state": core.control_state,
                                "error": "Manual mode requires a connected device and fresh capture frame",
                            })
                            return
                        core.control_state = "MANUAL"
                    elif self.path == "/control/emergency-stop":
                        core.control_state = "EMERGENCY_STOPPED"
                        swipe_cancelled = core.input_controller.emergency_stop()
                        self.send_json(200 if swipe_cancelled else 503, {
                            "control_state": core.control_state,
                            "swipe_cancelled": swipe_cancelled,
                            "error": None if swipe_cancelled else "Emergency stop could not cancel the active swipe",
                            "input_controller": core.input_controller.status(),
                        })
                        return
                    elif self.path == "/control/release-emergency":
                        core.input_controller.reset_emergency_stop()
                        core.control_state = "STOPPED"
                    self.send_json(200, {
                        "control_state": core.control_state,
                        "input_controller": core.input_controller.status(),
                    })
                elif self.path in {
                    "/recording/start",
                    "/recording/pause",
                    "/recording/resume",
                    "/recording/stop",
                    "/recording/save",
                }:
                    if self.path == "/recording/start":
                        length = int(self.headers.get("Content-Length", "0"))
                        payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                        status = core.status()
                        if (
                            status["device_status"] != "device"
                            or not status["running"]
                            or not status["control_enabled"]
                            or status.get("last_frame_age_seconds") is None
                            or status["last_frame_age_seconds"] > 3.0
                        ):
                            self.send_json(409, {
                                "started": False,
                                "error": "Recording requires a connected device and fresh capture frame",
                            })
                            return
                        frame = core.monitor.latest_frame(max_age_seconds=3.0)
                        if frame is None:
                            self.send_json(409, {
                                "started": False,
                                "error": "No fresh game frame is available",
                            })
                            return
                        resolution = (frame.width, frame.height)
                        if resolution != (1920, 1080):
                            self.send_json(409, {
                                "started": False,
                                "error": (
                                    "Recording requires a 1920x1080 frame; "
                                    f"current frame is {resolution[0]}x{resolution[1]}"
                                ),
                            })
                            return
                        fps = payload.get("fps", 2)
                        if type(fps) is not int or fps not in FrameRecorder.ALLOWED_FPS:
                            self.send_json(400, {
                                "started": False,
                                "error": "fps must be one of 1, 2, 5 or 10",
                            })
                            return
                        try:
                            manifest = core.dataset_manager.start_session(
                                payload.get("name"),
                                fps=fps,
                                record_inputs=payload.get("record_inputs") is True,
                            )
                            self.send_json(200, {"started": True, "manifest": manifest})
                        except (RuntimeError, FileExistsError) as exc:
                            self.send_json(409, {"started": False, "error": str(exc)})
                    elif self.path == "/recording/pause":
                        paused = core.dataset_manager.pause()
                        self.send_json(200 if paused else 409, {"paused": paused})
                    elif self.path == "/recording/resume":
                        resumed = core.dataset_manager.resume()
                        self.send_json(200 if resumed else 409, {"resumed": resumed})
                    elif self.path in {"/recording/stop", "/recording/save"}:
                        manifest = core.dataset_manager.stop()
                        if manifest is None:
                            self.send_json(409, {"saved": False, "error": "No active recording session"})
                        else:
                            session_dir = Path(manifest.get("path", "")) if manifest.get("path") else None
                            if session_dir is None:
                                active_path = Path("datasets") / "sessions" / manifest["session_name"]
                                session_dir = active_path
                            quality = core.quality_checker.check_session(session_dir)
                            manifest["quality"] = "usable" if quality["usable_for_training"] else "rejected"
                            manifest_path = session_dir / "manifest.json"
                            manifest_path.write_text(
                                json.dumps(manifest, ensure_ascii=False, indent=2),
                                encoding="utf-8",
                            )
                            self.send_json(200, {"saved": True, "manifest": manifest, "quality": quality})
                elif self.path == "/recording/quality-check":
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                    session_name = payload.get("session")
                    session_dir = Path("datasets") / "sessions" / session_name if session_name else None
                    if session_dir is None or not session_dir.is_dir():
                        self.send_json(404, {"error": "Session not found"})
                    else:
                        report = core.quality_checker.check_session(session_dir)
                        self.send_json(200, report)
                elif self.path.startswith("/sessions/") and self.path.endswith("/export"):
                    session_name = unquote(self.path[len("/sessions/"):-len("/export")])
                    export_path = core.dataset_manager.export_session(session_name)
                    if export_path is None:
                        self.send_json(404, {"error": "Session not found"})
                    else:
                        self.send_json(200, {"exported": True, "path": str(export_path)})
                elif self.path == "/configure":
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    updates = {}
                    if payload.get("adb_path"):
                        updates["adb_path"] = payload["adb_path"]
                    if payload.get("adb_port") is not None:
                        updates["adb_port"] = int(payload["adb_port"])
                    if payload.get("device"):
                        updates["device"] = payload["device"]
                    if payload.get("capture_fps") in (1, 2, 5, 10):
                        updates["capture_fps"] = int(payload["capture_fps"])
                    if "normal_attack_keys" in payload:
                        updates["normal_attack_keys"] = list(payload["normal_attack_keys"])
                    if "mouse_buttons" in payload:
                        updates["mouse_buttons"] = list(payload["mouse_buttons"])
                    if "navigation_destination" in payload:
                        destination = payload["navigation_destination"]
                        if destination is None:
                            updates["navigation_destination"] = None
                        elif (
                            isinstance(destination, dict)
                            and isinstance(destination.get("x"), (int, float))
                            and not isinstance(destination.get("x"), bool)
                            and isinstance(destination.get("y"), (int, float))
                            and not isinstance(destination.get("y"), bool)
                        ):
                            updates["navigation_destination"] = {
                                "x": float(destination["x"]),
                                "y": float(destination["y"]),
                            }
                        else:
                            self.send_json(400, {
                                "configured": False,
                                "error": "navigation_destination must contain numeric x and y",
                            })
                            return
                    if "manual_action_points" in payload:
                        points = payload["manual_action_points"]
                        if not isinstance(points, dict):
                            self.send_json(400, {"configured": False, "error": "manual_action_points must be an object"})
                            return
                        normalized_points = {}
                        for action in ("attack", "skill"):
                            point = points.get(action)
                            if point is None:
                                normalized_points[action] = None
                            elif (
                                isinstance(point, dict)
                                and isinstance(point.get("x"), int)
                                and not isinstance(point.get("x"), bool)
                                and isinstance(point.get("y"), int)
                                and not isinstance(point.get("y"), bool)
                                and 0 <= point["x"] <= 10000
                                and 0 <= point["y"] <= 10000
                            ):
                                normalized_points[action] = {
                                    "x": point["x"],
                                    "y": point["y"],
                                }
                            else:
                                self.send_json(400, {
                                    "configured": False,
                                    "error": f"Invalid {action} point",
                                })
                                return
                        updates["manual_action_points"] = normalized_points
                    save_config(updates)
                    config = load_config()
                    if config.get("capture_fps") in (1, 2, 5, 10):
                        core.frame_recorder.fps = int(config["capture_fps"])
                        core.frame_recorder.interval_seconds = 1.0 / core.frame_recorder.fps
                    core.input_recorder.configured_keys = {
                        "W", "A", "S", "D",
                        *[key.upper() for key in config.get("normal_attack_keys", [])],
                    }
                    core.input_recorder.mouse_buttons = {
                        button.lower() for button in config.get("mouse_buttons", [])
                    }
                    if any(key in updates for key in ("adb_path", "adb_port", "device")):
                        old_provider = core.monitor.provider
                        new_provider = core._make_capture_provider(
                            core.provider_name,
                            config.get("device"),
                        )
                        old_provider.close()
                        core.monitor.provider = new_provider
                        core.adb_provider = core._adb_provider_for(new_provider)
                        core._device_cache = (
                            detect_adb_devices(core.adb_provider.adb_path)
                            if core.adb_provider and core.adb_provider.adb_path else []
                        )
                        core._resolution_cache = (
                            core.adb_provider.get_resolution() if core.adb_provider else None
                        )
                        core._adb_version_cache = (
                            adb_version(core.adb_provider.adb_path)
                            if core.adb_provider else None
                        )
                        core.frame_recorder.provider = core.monitor.provider
                        core.input_controller.set_adb_capture(core.adb_provider)
                    if config.get("adb_port"):
                        port = int(config["adb_port"])
                        from .discovery import connect_device
                        connection = connect_device(
                            config.get("adb_path") or discover_adb(),
                            port,
                        )
                        self.send_json(200, {"configured": True, "connection": connection})
                    else:
                        self.send_json(200, {"configured": True})
                elif self.path == "/tap":
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    status = core.status()
                    error = self._manual_input_error(status)
                    if error:
                        self.send_json(409, {"sent": False, "error": error})
                        return
                    try:
                        x, y = self._read_point(payload, "x", "y")
                    except (KeyError, TypeError, ValueError):
                        self.send_json(400, {"sent": False, "error": "x and y must be integer coordinates"})
                        return
                    if not self._point_in_frame(x, y, status):
                        self.send_json(400, {"sent": False, "error": "Point is outside the current game frame"})
                        return
                    sent = core.input_controller.tap(x, y)
                    self.send_json(200 if sent else 503, {"sent": sent})
                elif self.path == "/swipe":
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    status = core.status()
                    error = self._manual_input_error(status)
                    if error:
                        self.send_json(409, {"sent": False, "error": error})
                        return
                    try:
                        x1, y1 = self._read_point(payload, "x1", "y1")
                        x2, y2 = self._read_point(payload, "x2", "y2")
                        duration_ms = payload["duration_ms"]
                        if (
                            isinstance(duration_ms, bool)
                            or not isinstance(duration_ms, int)
                            or not 100 <= duration_ms <= 1000
                        ):
                            raise ValueError("duration_ms must be between 100 and 1000")
                    except (KeyError, TypeError, ValueError):
                        self.send_json(400, {
                            "sent": False,
                            "error": "Swipe coordinates must be integers and duration_ms must be 100–1000",
                        })
                        return
                    if not all(
                        self._point_in_frame(x, y, status)
                        for x, y in ((x1, y1), (x2, y2))
                    ):
                        self.send_json(400, {"sent": False, "error": "Swipe point is outside the current game frame"})
                        return
                    sent = core.input_controller.swipe(x1, y1, x2, y2, duration_ms)
                    self.send_json(200 if sent else 503, {"sent": sent})
                else:
                    self.send_json(404, {"error": "Not found"})

            def log_message(self, fmt, *args):
                return

            def _manual_input_error(self, status: dict) -> str | None:
                if core.input_controller.is_emergency_stopped():
                    return "Emergency stop is active"
                if core.control_state != "MANUAL":
                    return "Select MANUAL MODE before sending input"
                if status.get("device_status") != "device":
                    return "No connected ADB device"
                age = status.get("last_frame_age_seconds")
                if not status.get("control_enabled") or age is None or age > 3.0:
                    return "No fresh game frame; manual input is blocked"
                return None

            @staticmethod
            def _read_point(payload: dict, x_key: str, y_key: str) -> tuple[int, int]:
                x, y = payload[x_key], payload[y_key]
                if (
                    isinstance(x, bool) or not isinstance(x, int)
                    or isinstance(y, bool) or not isinstance(y, int)
                ):
                    raise ValueError("coordinates must be integers")
                return x, y

            @staticmethod
            def _point_in_frame(x: int, y: int, status: dict) -> bool:
                resolution = status.get("frame_resolution") or status.get("screen_resolution")
                try:
                    width, height = (int(value) for value in resolution.split("x", 1))
                except (AttributeError, TypeError, ValueError):
                    return False
                return 0 <= x < width and 0 <= y < height

            def do_DELETE(self):
                if self.path.startswith("/map/sessions/"):
                    session_name = unquote(self.path[len("/map/sessions/"):])
                    deleted = core.map_recorder.delete_session(session_name)
                    self.send_json(200 if deleted else 404, {"deleted": deleted})
                elif self.path.startswith("/sessions/"):
                    session_name = unquote(self.path[len("/sessions/"):])
                    deleted = core.dataset_manager.delete_session(session_name)
                    self.send_json(200 if deleted else 404, {"deleted": deleted})
                else:
                    self.send_json(404, {"error": "Not found"})

        self.server = ThreadingHTTPServer((self.host, self.port), Handler)
        try:
            self.server.serve_forever(poll_interval=0.25)
        finally:
            self._ai_stop.set()
            self.monitor.stop()
            if self.pid_file.exists():
                self.pid_file.unlink()


def run_core(host: str = "127.0.0.1", port: int = 8765,
             provider: str = "adb", device: str | None = None,
             adb_path: str | None = None, adb_port: int | None = None):
    config_updates = {}
    if adb_path:
        config_updates["adb_path"] = adb_path
    if adb_port:
        config_updates["adb_port"] = adb_port
    if device:
        config_updates["device"] = device
    if config_updates:
        save_config(config_updates)
    PandoraCore(host, port, provider, device).start()
