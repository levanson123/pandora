from __future__ import annotations

import tkinter as tk
from tkinter import ttk
import base64
import math
import threading
import time
from io import BytesIO
from datetime import datetime

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None

from ..components import StatusCard
from ..theme import COLORS


def calculate_subsample_factor(
    image_width: int,
    image_height: int,
    preview_width: int,
    preview_height: int,
) -> int:
    if image_width <= 0 or image_height <= 0:
        return 1
    preview_width = max(1, preview_width)
    preview_height = max(1, preview_height)
    if image_width <= preview_width and image_height <= preview_height:
        return 1
    return max(
        1,
        (image_width + preview_width - 1) // preview_width,
        (image_height + preview_height - 1) // preview_height,
    )


def calculate_contain_size(
    image_width: int,
    image_height: int,
    preview_width: int,
    preview_height: int,
) -> tuple[int, int]:
    if image_width <= 0 or image_height <= 0:
        return 0, 0
    preview_width = max(1, preview_width)
    preview_height = max(1, preview_height)
    scale = min(preview_width / image_width, preview_height / image_height)
    return max(1, int(image_width * scale)), max(1, int(image_height * scale))


def map_preview_point(
    canvas_x: float,
    canvas_y: float,
    canvas_width: int,
    canvas_height: int,
    frame_width: int,
    frame_height: int,
) -> tuple[int, int] | None:
    if frame_width <= 0 or frame_height <= 0:
        return None
    displayed_width, displayed_height = calculate_contain_size(
        frame_width,
        frame_height,
        canvas_width,
        canvas_height,
    )
    left = (canvas_width - displayed_width) / 2
    top = (canvas_height - displayed_height) / 2
    if not (
        left <= canvas_x < left + displayed_width
        and top <= canvas_y < top + displayed_height
    ):
        return None
    x = int((canvas_x - left) * frame_width / displayed_width)
    y = int((canvas_y - top) * frame_height / displayed_height)
    return min(frame_width - 1, x), min(frame_height - 1, y)


class DashboardPage(ttk.Frame):
    def __init__(self, parent, api, app):
        super().__init__(parent)
        self.api = api
        self.app = app
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(1, weight=1)

        cards = ttk.Frame(self)
        cards.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        for column in range(6):
            cards.columnconfigure(column, weight=1)
        self.cards = {}
        card_names = (
            ("core", "Core"),
            ("emulator", "Emulator"),
            ("adb", "ADB"),
            ("capture", "Capture"),
            ("ai", "AI"),
            ("recording", "Recording"),
        )
        for column, (key, title) in enumerate(card_names):
            card = StatusCard(cards, title, key)
            card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 6, 0))
            self.cards[key] = card

        preview_panel = ttk.Frame(self, style="Panel.TFrame")
        preview_panel.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        preview_panel.rowconfigure(1, weight=1)
        preview_panel.columnconfigure(0, weight=1)
        ttk.Label(preview_panel, text="GAME PREVIEW", style="SectionTitle.TLabel").grid(
            row=0, column=0, sticky="w", padx=12, pady=(10, 6)
        )

        preview_frame = ttk.Frame(preview_panel, style="Preview.TFrame")
        preview_frame.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 8))
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)
        self.preview_canvas = tk.Canvas(
            preview_frame,
            background="#070A10",
            highlightthickness=0,
            relief="flat",
        )
        self.preview_canvas.grid(row=0, column=0, sticky="nsew")
        self.preview_canvas.create_text(
            10,
            10,
            text="NO CAPTURE FRAME",
            anchor="nw",
            fill=COLORS["secondary"],
            font=("Segoe UI", 11),
            tags=("empty_text",),
        )
        self.preview_image = None
        self.last_pil_image = None
        self._calibrating_action = None
        self._preview_drag_start = None
        self._preview_drag_canvas_start = None
        self._preview_drag_started_at = None
        self._preview_drag_moved = False
        self.preview_canvas.bind("<Configure>", self._redraw_preview)
        self.preview_canvas.bind("<ButtonPress-1>", self._preview_press)
        self.preview_canvas.bind("<B1-Motion>", self._preview_motion)
        self.preview_canvas.bind("<ButtonRelease-1>", self._preview_release)

        info = ttk.Frame(preview_panel)
        info.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))
        for column in range(4):
            info.columnconfigure(column, weight=1)
        self.preview_info = {}
        for column, key in enumerate(("resolution", "fps", "timestamp", "freeze")):
            label = ttk.Label(info, text="-", style="Secondary.TLabel", anchor="w")
            label.grid(row=0, column=column, sticky="ew")
            self.preview_info[key] = label

        right = ttk.Frame(self)
        right.grid(row=1, column=1, sticky="nsew")
        right.rowconfigure(5, weight=1)
        right.columnconfigure(0, weight=1)

        control = ttk.Frame(right, style="Panel.TFrame")
        control.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(control, text="BOT CONTROL", style="SectionTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6)
        )
        self.control_status = ttk.Label(control, text="STOPPED", style="CardStatus.TLabel")
        self.control_status.grid(row=1, column=0, columnspan=2, sticky="w", padx=12)
        self.control_buttons = {}
        buttons = (
            ("start", "START", "/control/start"),
            ("pause", "PAUSE", "/control/pause"),
            ("resume", "RESUME", "/control/resume"),
            ("manual", "MANUAL MODE", "/control/manual"),
            ("stop", "EMERGENCY STOP", "/control/emergency-stop"),
            ("release", "RELEASE STOP", "/control/release-emergency"),
        )
        for index, (key, text, path) in enumerate(buttons):
            row = 2 + index // 2
            column = index % 2
            button = ttk.Button(control, text=text, command=lambda p=path: self.control_request(p))
            button.grid(row=row, column=column, sticky="ew", padx=(12 if column == 0 else 4, 12 if column == 1 else 4), pady=4)
            control.columnconfigure(column, weight=1)
            self.control_buttons[key] = button

        manual = ttk.Frame(right, style="Panel.TFrame")
        manual.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(manual, text="MANUAL INPUT", style="SectionTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 4)
        )
        self.manual_hint = ttk.Label(
            manual,
            text="Manual Mode → click preview to tap; drag to swipe joystick.",
            style="Secondary.TLabel",
            wraplength=330,
        )
        self.manual_hint.grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=3)
        self.action_points = {"attack": None, "skill": None}
        self.manual_buttons = {}
        manual_actions = (
            ("set_attack", "SET ATTACK", lambda: self._arm_calibration("attack")),
            ("set_skill", "SET SKILL", lambda: self._arm_calibration("skill")),
            ("attack", "ATTACK", lambda: self._send_action_point("attack")),
            ("skill", "SKILL", lambda: self._send_action_point("skill")),
        )
        for index, (key, text, callback) in enumerate(manual_actions):
            row = 2 + index // 2
            column = index % 2
            button = ttk.Button(manual, text=text, command=callback)
            button.grid(row=row, column=column, sticky="ew", padx=12, pady=3)
            manual.columnconfigure(column, weight=1)
            self.manual_buttons[key] = button
        self.action_point_status = ttk.Label(
            manual,
            text="Attack: not set · Skill: not set",
            style="Secondary.TLabel",
        )
        self.action_point_status.grid(row=4, column=0, columnspan=2, sticky="w", padx=12, pady=(2, 8))

        recording_panel = ttk.Frame(right, style="Panel.TFrame")
        recording_panel.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(recording_panel, text="IMAGE RECORDING", style="SectionTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 2)
        )
        self.recording_status = ttk.Label(
            recording_panel,
            text="IDLE · 1920x1080 · 2 FPS",
            style="Secondary.TLabel",
        )
        self.recording_status.grid(
            row=1, column=0, columnspan=2, sticky="w", padx=12, pady=2
        )
        self.recording_buttons = {}
        for column, (key, text) in enumerate(
            (("start", "START RECORDING"), ("stop", "STOP & SAVE"))
        ):
            button = ttk.Button(
                recording_panel,
                text=text,
                command=lambda action=key: self._recording_request(action),
            )
            button.grid(row=2, column=column, sticky="ew", padx=12, pady=(3, 8))
            recording_panel.columnconfigure(column, weight=1)
            self.recording_buttons[key] = button
        self._recording_request_pending = False
        self._recording_result = None

        map_recording = ttk.Frame(right, style="Panel.TFrame")
        map_recording.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(
            map_recording,
            text="MAP JOURNEY RECORDER",
            style="SectionTitle.TLabel",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 2))
        self.map_recording_status = ttk.Label(
            map_recording,
            text="IDLE · Tracking: -",
            style="Secondary.TLabel",
        )
        self.map_recording_status.grid(
            row=1, column=0, columnspan=2, sticky="w", padx=12, pady=2
        )
        self.map_recording_buttons = {}
        for column, (key, text) in enumerate(
            (("start", "START MAP"), ("stop", "STOP MAP"))
        ):
            button = ttk.Button(
                map_recording,
                text=text,
                command=lambda action=key: self._map_recording_request(action),
            )
            button.grid(row=2, column=column, sticky="ew", padx=12, pady=(3, 8))
            map_recording.columnconfigure(column, weight=1)
            self.map_recording_buttons[key] = button
        self._map_recording_request_pending = False

        perf = ttk.Frame(right, style="Panel.TFrame")
        perf.grid(row=4, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(perf, text="PERFORMANCE", style="SectionTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6)
        )
        self.performance = {}
        for row, key in enumerate(
            ("cpu", "ram", "gpu", "fps", "latency", "freeze", "input_latency")
        ):
            ttk.Label(perf, text=key.replace("_", " ").upper(), style="Secondary.TLabel").grid(
                row=row + 1, column=0, sticky="w", padx=12, pady=2
            )
            value = ttk.Label(perf, text="N/A", style="Text.TLabel")
            value.grid(row=row + 1, column=1, sticky="e", padx=12, pady=2)
            self.performance[key] = value

        activity = ttk.Frame(right, style="Panel.TFrame")
        activity.grid(row=4, column=0, sticky="nsew")
        ttk.Label(activity, text="RECENT ACTIVITY", style="SectionTitle.TLabel").pack(
            anchor="w", padx=12, pady=(10, 6)
        )
        self.activity_text = tk.Text(activity, height=8, wrap="word", relief="flat")
        self.activity_text.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.activity_text.configure(
            background=COLORS["panel"],
            foreground=COLORS["secondary"],
            insertbackground=COLORS["text"],
            font=("Segoe UI", 9),
            borderwidth=0,
        )

    def _map_recording_request(self, action: str):
        if self._map_recording_request_pending:
            return
        self._map_recording_request_pending = True
        for button in self.map_recording_buttons.values():
            button.configure(state="disabled")
        self.map_recording_status.configure(
            text="Starting map recording…" if action == "start" else "Stopping map recording…"
        )
        path = "/map/start" if action == "start" else "/map/stop"
        payload = {"hz": 3} if action == "start" else None
        threading.Thread(
            target=lambda: self._map_recording_worker(path, payload),
            daemon=True,
        ).start()

    def _map_recording_worker(self, path: str, payload: dict | None):
        try:
            response = self.api.post(path, payload)
            error = None
        except Exception as exc:
            response = None
            error = str(exc)
        self.app.root.after(
            0,
            lambda: self._finish_map_recording_request(response, error),
        )

    def _finish_map_recording_request(
        self,
        response: dict | None,
        error: str | None,
    ):
        self._map_recording_request_pending = False
        if error or response is None:
            self.app.notify("Map recording failed: " + (error or "No response"))
        elif response.get("started") is True:
            manifest = response.get("manifest") or {}
            self.map_recording_status.configure(
                text=f"RECORDING · {manifest.get('session_name')} · 3 Hz"
            )
        elif response.get("stopped") is True:
            manifest = response.get("manifest") or {}
            self.map_recording_status.configure(
                text=(
                    f"IDLE · {manifest.get('sample_count', 0)} samples · "
                    f"{manifest.get('lost_count', 0)} LOST"
                )
            )

    def _recording_request(self, action: str):
        if self._recording_request_pending:
            return
        if action == "start":
            self._recording_result = None
        self._recording_request_pending = True
        for button in self.recording_buttons.values():
            button.configure(state="disabled")
        for button in self.map_recording_buttons.values():
            button.configure(state="disabled")
        self.recording_status.configure(
            text="Starting recording…" if action == "start" else "Saving recording…"
        )
        path = "/recording/start" if action == "start" else "/recording/stop"
        payload = {"fps": 2, "record_inputs": False} if action == "start" else None
        threading.Thread(
            target=self._recording_worker,
            args=(action, path, payload),
            daemon=True,
        ).start()

    def _recording_worker(self, action: str, path: str, payload: dict | None):
        try:
            response = self.api.post(path, payload)
            error = None
        except Exception as exc:
            response = None
            error = str(exc)
        self.app.root.after(
            0,
            lambda: self._finish_recording_request(action, response, error),
        )

    def _finish_recording_request(
        self,
        action: str,
        response: dict | None,
        error: str | None,
    ):
        self._recording_request_pending = False
        if error or response is None:
            self.app.notify("Recording command failed: " + (error or "No response"))
        elif action == "start":
            manifest = response.get("manifest") or {}
            self.recording_status.configure(
                text=f"RECORDING · {manifest.get('session_name', 'new session')} · 2 FPS"
            )
        else:
            manifest = response.get("manifest") or {}
            session = manifest.get("session_name", "session")
            saved_frames = manifest.get("frame_count", 0)
            duplicates = manifest.get("duplicate_frame_count", 0)
            self._recording_result = (
                f"SAVED · {session} · {saved_frames} images · "
                f"{duplicates} duplicates skipped · "
                f"{manifest.get('capture_failure_count', 0)} capture errors · "
                f"{manifest.get('resolution_mismatch_count', 0)} wrong-size frames"
            )
            self.recording_status.configure(text=self._recording_result)

    def control_request(self, path: str):
        if path == "/control/release-emergency":
            confirmed = tk.messagebox.askyesno(
                "Release Emergency Stop",
                "Mở khóa điều khiển thủ công?",
                icon="warning",
            )
            if not confirmed:
                return
        if path == "/control/emergency-stop":
            self._clear_preview_gesture()
        for button in self.control_buttons.values():
            button.configure(state="disabled")
        self.control_status.configure(text="PROCESSING")
        threading.Thread(
            target=self._send_control,
            args=(path,),
            daemon=True,
        ).start()

    def _send_control(self, path: str):
        try:
            response = self.api.post(path)
            message = response.get("control_state", "COMPLETE")
            error = None
            if path == "/control/emergency-stop" and response.get("swipe_cancelled") is False:
                error = "Emergency stop is active, but the current swipe could not be cancelled."
        except Exception as exc:
            message = "FAILED"
            error = str(exc)
        self.app.root.after(0, lambda: self._finish_control(message, error))

    def _finish_control(self, message: str, error: str | None):
        self.control_status.configure(text=message)
        status = self.app.status
        emergency_stopped = bool(status and status.get("control_state") == "EMERGENCY_STOPPED")
        connected = bool(status and status.get("device_status") == "device")
        capturing = bool(status and status.get("control_enabled"))
        for key, button in self.control_buttons.items():
            enabled = key == "stop" or (key == "release" and emergency_stopped)
            if key in {"manual", "start"}:
                enabled = connected and capturing and not emergency_stopped
            if key == "pause":
                enabled = bool(status and status.get("control_state") == "RUNNING")
            if key == "resume":
                enabled = bool(status and status.get("control_state") == "PAUSED")
            button.configure(state="normal" if enabled else "disabled")
        if error:
            self.app.notify("Control command failed: " + error)

    def _manual_input_ready(self) -> bool:
        status = self.app.status
        return bool(
            status
            and status.get("running")
            and status.get("device_status") == "device"
            and status.get("control_state") == "MANUAL"
            and status.get("control_enabled")
            and status.get("last_frame_age_seconds") is not None
            and status.get("last_frame_age_seconds") <= 3.0
        )

    def _update_action_point_status(self):
        labels = []
        for name in ("attack", "skill"):
            point = self.action_points.get(name)
            if not (
                isinstance(point, dict)
                and isinstance(point.get("x"), int)
                and isinstance(point.get("y"), int)
            ):
                point = None
            labels.append(
                f"{name.title()}: ({point['x']},{point['y']})"
                if point else f"{name.title()}: not set"
            )
        self.action_point_status.configure(text=" · ".join(labels))

    def _update_manual_controls(self):
        status = self.app.status
        ready = self._manual_input_ready()
        calibrate = bool(
            status
            and status.get("running")
            and status.get("device_status") == "device"
            and status.get("control_enabled")
            and status.get("control_state") != "EMERGENCY_STOPPED"
        )
        self.manual_buttons["set_attack"].configure(
            state="normal" if calibrate else "disabled"
        )
        self.manual_buttons["set_skill"].configure(
            state="normal" if calibrate else "disabled"
        )
        self.manual_buttons["attack"].configure(
            state="normal" if ready and self.action_points["attack"] else "disabled"
        )
        self.manual_buttons["skill"].configure(
            state="normal" if ready and self.action_points["skill"] else "disabled"
        )

    def _arm_calibration(self, action: str):
        self._calibrating_action = action
        self.manual_hint.configure(
            text=f"Click the {action} button in the game preview to save its position."
        )

    def _preview_point(self, event):
        if self.last_pil_image is None:
            return None
        frame_width, frame_height = self.last_pil_image.size
        return map_preview_point(
            event.x,
            event.y,
            self.preview_canvas.winfo_width(),
            self.preview_canvas.winfo_height(),
            frame_width,
            frame_height,
        )

    def _preview_press(self, event):
        status = self.app.status
        age = status.get("last_frame_age_seconds") if status else None
        if (
            not status
            or not status.get("running")
            or not status.get("control_enabled")
            or age is None
            or age > 3.0
        ):
            self.manual_hint.configure(text="Wait for a fresh game frame before using the preview.")
            return "break"
        point = self._preview_point(event)
        if point is None:
            return "break"
        self._preview_drag_start = point
        self._preview_drag_canvas_start = (event.x, event.y)
        self._preview_drag_started_at = time.monotonic()
        self._preview_drag_moved = False
        return "break"

    def _preview_motion(self, event):
        if self._preview_drag_canvas_start is None:
            return "break"
        start_x, start_y = self._preview_drag_canvas_start
        self._preview_drag_moved = self._preview_drag_moved or (
            math.hypot(event.x - start_x, event.y - start_y) >= 6
        )
        return "break"

    def _preview_release(self, event):
        start = self._preview_drag_start
        moved = self._preview_drag_moved
        started_at = self._preview_drag_started_at
        self._clear_preview_gesture()
        if start is None:
            return "break"
        point = self._preview_point(event)
        if point is None:
            self.manual_hint.configure(text="Point is outside the visible game frame.")
            return "break"
        if self._calibrating_action:
            action = self._calibrating_action
            self._calibrating_action = None
            self._save_action_point(action, point)
            return "break"
        if not self._manual_input_ready():
            self.manual_hint.configure(text="Select MANUAL MODE and wait for a fresh frame.")
            return "break"
        if moved:
            duration_ms = int((time.monotonic() - started_at) * 1000) if started_at else 100
            duration_ms = max(100, min(1000, duration_ms))
            self._send_manual_action(
                "/swipe",
                {
                    "x1": start[0],
                    "y1": start[1],
                    "x2": point[0],
                    "y2": point[1],
                    "duration_ms": duration_ms,
                },
                "Joystick swipe",
            )
        else:
            self._send_manual_action(
                "/tap",
                {"x": point[0], "y": point[1]},
                "Tap",
            )
        return "break"

    def _clear_preview_gesture(self):
        self._preview_drag_start = None
        self._preview_drag_canvas_start = None
        self._preview_drag_started_at = None
        self._preview_drag_moved = False

    def _save_action_point(self, action: str, point: tuple[int, int]):
        points = dict(self.action_points)
        points[action] = {"x": point[0], "y": point[1]}
        self.manual_hint.configure(text=f"Saving {action} position…")
        threading.Thread(
            target=self._save_action_point_worker,
            args=(action, point, points),
            daemon=True,
        ).start()

    def _save_action_point_worker(self, action: str, point: tuple[int, int], points: dict):
        try:
            response = self.api.post("/configure", {"manual_action_points": points})
            if response.get("configured") is not True:
                raise RuntimeError(response.get("error", "Could not save action position"))
            error = None
        except Exception as exc:
            error = str(exc)
        self.app.root.after(
            0,
            lambda: self._finish_action_point(action, point, error),
        )

    def _finish_action_point(self, action: str, point: tuple[int, int], error: str | None):
        if error:
            self.manual_hint.configure(text=f"Could not save {action} position.")
            self.app.notify("Action position save failed: " + error)
            return
        self.action_points[action] = {"x": point[0], "y": point[1]}
        self._update_action_point_status()
        self._update_manual_controls()
        self.manual_hint.configure(text=f"{action.title()} position saved.")

    def _send_action_point(self, action: str):
        point = self.action_points.get(action)
        if point is None:
            self.manual_hint.configure(text=f"Set the {action} position first.")
            return
        self._send_manual_action(
            "/tap",
            {"x": point["x"], "y": point["y"]},
            action.title(),
        )

    def _send_manual_action(self, path: str, payload: dict, label: str):
        if not self._manual_input_ready():
            self.manual_hint.configure(text="Select MANUAL MODE and wait for a fresh frame.")
            return
        self.manual_hint.configure(text=f"Sending {label}…")
        threading.Thread(
            target=self._manual_action_worker,
            args=(path, payload, label),
            daemon=True,
        ).start()

    def _manual_action_worker(self, path: str, payload: dict, label: str):
        try:
            response = self.api.post(path, payload)
            if response.get("sent") is not True:
                raise RuntimeError(response.get("error", f"{label} was rejected"))
            error = None
        except Exception as exc:
            error = str(exc)
        self.app.root.after(0, lambda: self._finish_manual_action(label, error))

    def _finish_manual_action(self, label: str, error: str | None):
        if error:
            self.manual_hint.configure(text=f"{label} failed.")
            self.app.notify(f"{label} failed: {error}")
        else:
            self.manual_hint.configure(text=f"{label} sent.")

    def set_status(self, status: dict | None):
        if status is None:
            for button in self.manual_buttons.values():
                button.configure(state="disabled")
            for button in self.control_buttons.values():
                button.configure(state="disabled")
            for button in self.recording_buttons.values():
                button.configure(state="disabled")
            for card in self.cards.values():
                card.set_status("OFFLINE", "Core not reachable", COLORS["danger"])
            self.control_status.configure(text="DISCONNECTED")
            self.recording_status.configure(text="CORE OFFLINE")
            self.map_recording_status.configure(text="CORE OFFLINE")
            self.preview_image = None
            self.last_pil_image = None
            self.preview_canvas.delete("preview_image")
            self.preview_canvas.delete("empty_text")
            self.preview_canvas.create_text(
                10,
                10,
                text="CORE OFFLINE",
                anchor="nw",
                fill=COLORS["danger"],
                font=("Segoe UI", 11),
                tags=("empty_text",),
            )
            self.preview_info["resolution"].configure(text="Resolution: N/A")
            self.preview_info["fps"].configure(text="FPS: N/A")
            self.preview_info["timestamp"].configure(text="Timestamp: N/A")
            self.preview_info["freeze"].configure(text="Freeze: N/A")
            self.activity_text.delete("1.0", "end")
            self.activity_text.insert("1.0", "No Core connection.\n")
            return

        devices = status.get("devices") or []
        connected_device = any(device.get("status") == "device" for device in devices)
        mumu_running = bool(status.get("mumu_instances"))
        capturing = bool(status.get("running"))
        recording = (status.get("recording") or {}).get("status", "STOPPED")
        recording_data = status.get("recording") or {}
        frame_recording = recording_data.get("frames") or {}
        ai_status = (status.get("ai_modules") or {}).get("vision", {}).get("status")
        vision_data = (status.get("ai_modules") or {}).get("vision") or {}
        tracking = vision_data.get("minimap_tracking") or {}
        map_recording = status.get("map_recording") or {}
        points = status.get("manual_action_points") or {}
        self.action_points = {
            "attack": points.get("attack"),
            "skill": points.get("skill"),
        }
        self._update_action_point_status()

        self.cards["core"].set_status(
            "ONLINE",
            f"PID {status.get('pid', '-')} · {status.get('uptime_seconds', 0):.0f}s",
            COLORS["success"],
        )
        self.cards["emulator"].set_status(
            "CONNECTED" if connected_device else "DISCONNECTED",
            "MuMu process running" if mumu_running else "MuMu process not detected",
            COLORS["success"] if connected_device else COLORS["danger"],
        )
        adb_error = status.get("adb_path") is None
        self.cards["adb"].set_status(
            "ERROR" if adb_error else ("CONNECTED" if connected_device else "DISCONNECTED"),
            status.get("adb_path") or "ADB executable not found",
            COLORS["danger"] if adb_error else (COLORS["success"] if connected_device else COLORS["danger"]),
        )
        capture_error = bool(status.get("error"))
        self.cards["capture"].set_status(
            "STOPPED" if not capturing else ("ERROR" if capture_error else "RUNNING"),
            status.get("error") or "Capture monitor active",
            COLORS["danger"] if capture_error or not capturing else COLORS["success"],
        )
        self.cards["ai"].set_status(
            "ACTIVE" if ai_status == "ACTIVE" else "WAITING",
            "Real frame observation",
            COLORS["warning"],
        )
        self.cards["recording"].set_status(
            recording,
            (
                f"{recording_data.get('active_session') or 'Image dataset'} · "
                f"{frame_recording.get('saved_frame_count', 0)} images"
            ),
            COLORS["success"] if recording == "RECORDING" else COLORS["secondary"],
        )
        self.recording_status.configure(
            text=self._recording_result
            if recording == "IDLE" and self._recording_result
            else (
                f"{recording} · {frame_recording.get('saved_frame_count', 0)} saved · "
                f"{frame_recording.get('duplicate_count', 0)} duplicates skipped · "
                f"{frame_recording.get('capture_failure_count', 0)} capture errors · "
                f"{frame_recording.get('resolution_mismatch_count', 0)} wrong-size"
            )
        )
        map_status = map_recording.get("status", "IDLE")
        tracking_status = tracking.get("status", "IDLE")
        tracking_confidence = tracking.get("confidence", 0.0)
        self.map_recording_status.configure(
            text=(
                f"{map_status} · samples {map_recording.get('sample_count', 0)} · "
                f"{tracking_status} {tracking_confidence:.2f}"
            )
        )

        control_state = status.get("control_state", "STOPPED")
        self.control_status.configure(text=control_state)

        cpu = status.get("cpu_percent")
        ram = status.get("ram_mb")
        fps = status.get("fps")
        latency = status.get("latency_seconds")
        self.performance["cpu"].configure(text=f"{cpu:.1f}%" if cpu is not None else "N/A")
        self.performance["ram"].configure(text=f"{ram:.1f} MB" if ram is not None else "N/A")
        self.performance["gpu"].configure(text="N/A")
        self.performance["fps"].configure(text=str(fps) if fps is not None else "N/A")
        self.performance["latency"].configure(
            text=f"{latency * 1000:.1f} ms" if latency is not None else "N/A"
        )
        age = status.get("last_frame_age_seconds")
        frozen = capture_error and status.get("error") == "Capture is frozen"
        self.performance["freeze"].configure(
            text="YES" if frozen else ("NO" if capturing and status.get("control_enabled") else "N/A")
        )
        self.performance["input_latency"].configure(text="N/A")

        resolution = status.get("screen_resolution")
        self.preview_info["resolution"].configure(
            text=f"Resolution: {resolution or 'N/A'}"
        )
        self.preview_info["fps"].configure(text=f"FPS: {fps if fps is not None else 'N/A'}")
        if age is not None and age <= 3.0:
            self.preview_info["timestamp"].configure(text="Timestamp: LIVE")
        else:
            self.preview_info["timestamp"].configure(text="Timestamp: N/A")
        self.preview_info["freeze"].configure(text=f"Freeze: {'YES' if frozen else 'NO'}")

        emergency_stopped = control_state == "EMERGENCY_STOPPED"
        self.control_buttons["start"].configure(
            state=(
                "disabled"
                if not connected_device or not capturing or not status.get("control_enabled") or emergency_stopped
                else "normal"
            )
        )
        self.control_buttons["pause"].configure(
            state="normal" if control_state == "RUNNING" else "disabled"
        )
        self.control_buttons["resume"].configure(
            state="normal" if control_state == "PAUSED" and not emergency_stopped else "disabled"
        )
        self.control_buttons["manual"].configure(
            state=(
                "normal"
                if connected_device and capturing and status.get("control_enabled") and not emergency_stopped
                else "disabled"
            )
        )
        self.control_buttons["stop"].configure(
            state="normal" if capturing else "disabled"
        )
        self.control_buttons["release"].configure(
            state="normal" if emergency_stopped else "disabled"
        )
        frame_age = status.get("last_frame_age_seconds")
        can_record = bool(
            connected_device
            and capturing
            and status.get("control_enabled")
            and frame_age is not None
            and frame_age <= 3.0
            and status.get("screen_resolution") == "1920x1080"
        )
        active_recording = recording in {"RECORDING", "PAUSED"}
        if not self._recording_request_pending:
            self.recording_buttons["start"].configure(
                state="normal" if can_record and not active_recording else "disabled"
            )
            self.recording_buttons["stop"].configure(
                state="normal" if active_recording else "disabled"
            )
        if not self._map_recording_request_pending:
            map_active = map_status == "RECORDING"
            self.map_recording_buttons["start"].configure(
                state="normal" if can_record and not map_active else "disabled"
            )
            self.map_recording_buttons["stop"].configure(
                state="normal" if map_active else "disabled"
            )
        self._update_manual_controls()

        self.activity_text.delete("1.0", "end")
        activity = [
            f"Core: {'Online' if status.get('running') else 'Stopped'}",
            f"Capture: {'Running' if capturing else 'Stopped'}",
            f"Emulator: {'Connected' if connected_device else 'Disconnected'}",
            f"Recording: {recording}",
            f"Bot state: {control_state}",
            f"Vision: {'ACTIVE' if ai_status == 'ACTIVE' else 'WAITING'}",
        ]
        self.activity_text.insert("1.0", "\n".join(activity) + "\n")

    def set_frame(self, frame: dict | None):
        status = self.app.status
        if status is None:
            self.preview_image = None
            self.last_pil_image = None
            self.preview_canvas.delete("preview_image")
            self.preview_canvas.delete("empty_text")
            self.preview_canvas.create_text(
                10,
                10,
                text="CORE OFFLINE",
                anchor="nw",
                fill=COLORS["danger"],
                font=("Segoe UI", 11),
                tags=("empty_text",),
            )
            return
        if not status.get("running"):
            self.preview_info["timestamp"].configure(text="Timestamp: N/A")
            return
        age = status.get("last_frame_age_seconds")
        if age is not None and age > 3.0:
            self.preview_canvas.delete("preview_image")
            self.preview_canvas.delete("empty_text")
            self.preview_canvas.create_text(
                10,
                10,
                text="STALE FRAME HIDDEN",
                anchor="nw",
                fill=COLORS["warning"],
                font=("Segoe UI", 11),
                tags=("empty_text",),
            )
            self.preview_info["timestamp"].configure(text="Timestamp: STALE")
            return
        if not frame:
            self.preview_canvas.delete("preview_image")
            self.preview_canvas.delete("empty_text")
            self.preview_canvas.create_text(
                10,
                10,
                text="NO CAPTURE FRAME",
                anchor="nw",
                fill=COLORS["secondary"],
                font=("Segoe UI", 11),
                tags=("empty_text",),
            )
            return
        encoded = frame.get("png_base64")
        if not encoded:
            self.preview_canvas.delete("preview_image")
            self.preview_canvas.delete("empty_text")
            self.preview_canvas.create_text(
                10,
                10,
                text="NO CAPTURE FRAME",
                anchor="nw",
                fill=COLORS["secondary"],
                font=("Segoe UI", 11),
                tags=("empty_text",),
            )
            return
        try:
            if Image is None or ImageTk is None:
                raise RuntimeError("Pillow is required to render the full game frame")
            base64_started = time.perf_counter()
            data = base64.b64decode(encoded)
            base64_ms = (time.perf_counter() - base64_started) * 1000.0
            decode_started = time.perf_counter()
            pil_image = Image.open(BytesIO(data)).convert("RGB")
            decode_ms = (time.perf_counter() - decode_started) * 1000.0
            frame_width, frame_height = pil_image.size
            self.preview_info["resolution"].configure(
                text=f"Resolution: {frame_width}x{frame_height}"
            )
            if status is not None:
                fps = status.get("fps")
                self.preview_info["fps"].configure(
                    text=f"FPS: {fps if fps is not None else 'N/A'}"
                )
            self.last_pil_image = pil_image
            self._redraw_preview()
            timestamp = frame.get("timestamp")
            if timestamp:
                try:
                    text = datetime.fromtimestamp(float(timestamp)).strftime("%H:%M:%S")
                    self.preview_info["timestamp"].configure(text=f"Timestamp: {text}")
                except (ValueError, TypeError, OSError):
                    self.preview_info["timestamp"].configure(text="Timestamp: N/A")
            __import__("threading").Thread(
                target=self.app.send_pipeline_metrics,
                args=(base64_ms, decode_ms),
                daemon=True,
            ).start()
        except (tk.TclError, ValueError, RuntimeError, OSError):
            self.preview_canvas.delete("preview_image")
            self.preview_canvas.delete("empty_text")
            self.preview_canvas.create_text(
                10,
                10,
                text="FRAME RENDER ERROR",
                anchor="nw",
                fill=COLORS["danger"],
                font=("Segoe UI", 11),
                tags=("empty_text",),
            )

    def _redraw_preview(self, _event=None):
        if self.last_pil_image is None or Image is None or ImageTk is None:
            return
        canvas_width = max(1, self.preview_canvas.winfo_width())
        canvas_height = max(1, self.preview_canvas.winfo_height())
        source = self.last_pil_image
        source_width, source_height = source.size
        scale = min(canvas_width / source_width, canvas_height / source_height)
        target_width = max(1, int(source_width * scale))
        target_height = max(1, int(source_height * scale))
        resize_started = time.perf_counter()
        resized = source.resize((target_width, target_height), Image.Resampling.LANCZOS)
        resize_ms = (time.perf_counter() - resize_started) * 1000.0
        draw_started = time.perf_counter()
        photo = ImageTk.PhotoImage(resized)
        self.preview_image = photo
        self.preview_canvas.delete("preview_image")
        self.preview_canvas.delete("empty_text")
        self.preview_canvas.create_image(
            canvas_width // 2,
            canvas_height // 2,
            image=photo,
            anchor="center",
            tags=("preview_image",),
        )
        draw_ms = (time.perf_counter() - draw_started) * 1000.0
        __import__("threading").Thread(
            target=self.app.send_pipeline_metrics,
            args=(0.0, 0.0),
            kwargs={"resize_ms": resize_ms, "draw_ms": draw_ms},
            daemon=True,
        ).start()
