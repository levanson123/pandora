from __future__ import annotations

import ctypes
import json
import os
import queue
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path

from .models import InputEvent


WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208

VK_NAMES = {
    0x57: "W",
    0x41: "A",
    0x53: "S",
    0x44: "D",
}


class KeyboardLlHookStruct(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class MouseLlHookStruct(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class InputRecorder:
    def __init__(
        self,
        keys: tuple[str, ...] = ("W", "A", "S", "D"),
        attack_keys: tuple[str, ...] = (),
        mouse_buttons: tuple[str, ...] = ("left", "right"),
        queue_size: int = 5000,
        foreground_match=None,
    ):
        self.configured_keys = {key.upper() for key in (*keys, *attack_keys)}
        self.mouse_buttons = {button.lower() for button in mouse_buttons}
        self.foreground_match = foreground_match
        self.events = queue.Queue(maxsize=queue_size)
        self.history = deque(maxlen=100000)
        self.queue_size = queue_size
        self.queue_overflow_count = 0
        self.recording = False
        self.paused = False
        self._key_down_ns: dict[str, int] = {}
        self._held_keys: set[str] = set()
        self._lock = threading.Lock()
        self._keyboard_hook = None
        self._mouse_hook = None
        self._thread = None
        self._stop_event = threading.Event()
        self._writer_thread = None
        self._session_dir = None
        self.event_count = 0
        self._mouse_down_ns: dict[str, int] = {}
        self._hook_thread_id = None

    def is_foreground_mumu(self) -> bool:
        if self.foreground_match is not None:
            try:
                return bool(self.foreground_match())
            except Exception:
                return False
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

    def start(self) -> bool:
        if os.name != "nt":
            return False
        with self._lock:
            if self.recording:
                return True
            self.recording = True
            self.paused = False
            self._stop_event.clear()
        if self._session_dir is not None:
            self._writer_thread = threading.Thread(
                target=self._writer_loop,
                name="pandora-input-writer",
                daemon=True,
            )
            self._writer_thread.start()
        self._thread = threading.Thread(
            target=self._hook_thread,
            name="pandora-input-hook",
            daemon=True,
        )
        self._thread.start()
        return True

    def pause(self) -> None:
        with self._lock:
            self.paused = True

    def resume(self) -> None:
        with self._lock:
            self.paused = False

    def stop(self) -> None:
        with self._lock:
            self.recording = False
        self._stop_event.set()
        if os.name == "nt":
            try:
                if self._hook_thread_id is not None:
                    ctypes.windll.user32.PostThreadMessageW(
                        self._hook_thread_id,
                        0x0012,
                        0,
                        0,
                    )
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._thread = None
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=2.0)
        self._writer_thread = None

    def set_session_dir(self, session_dir: str | Path | None) -> None:
        self._session_dir = Path(session_dir) if session_dir is not None else None

    def _writer_loop(self) -> None:
        if self._session_dir is None:
            return
        self._session_dir.mkdir(parents=True, exist_ok=True)
        event_path = self._session_dir / "input_events.jsonl"
        with event_path.open("a", encoding="utf-8") as stream:
            while True:
                try:
                    event = self.events.get(timeout=0.1)
                    stream.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
                    stream.flush()
                    self.event_count += 1
                    self.events.task_done()
                except queue.Empty:
                    if self._stop_event.is_set() and self.events.empty():
                        break

    def held_keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._held_keys))

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "recording": self.recording,
                "paused": self.paused,
                "held_keys": tuple(sorted(self._held_keys)),
                "queue_depth": self.events.qsize(),
                "queue_overflow_count": self.queue_overflow_count,
                "foreground_allowed": self.is_foreground_mumu(),
                "event_count": self.event_count,
            }

    def _enqueue(self, event: InputEvent) -> None:
        self.history.append(event)
        try:
            self.events.put_nowait(event)
        except queue.Full:
            with self._lock:
                self.queue_overflow_count += 1

    def _hook_thread(self) -> None:
        self._hook_thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        keyboard_callback = ctypes.WINFUNCTYPE(
            ctypes.c_longlong,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )(self._keyboard_callback)
        mouse_callback = ctypes.WINFUNCTYPE(
            ctypes.c_longlong,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )(self._mouse_callback)

        module = kernel32.GetModuleHandleW(None)
        self._keyboard_hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, keyboard_callback, module, 0
        )
        self._mouse_hook = user32.SetWindowsHookExW(
            WH_MOUSE_LL, mouse_callback, module, 0
        )

        msg = wintypes.MSG()
        while not self._stop_event.is_set():
            result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if result in (0, -1):
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._keyboard_hook:
            user32.UnhookWindowsHookEx(self._keyboard_hook)
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
        self._keyboard_hook = None
        self._mouse_hook = None

    def _keyboard_callback(self, code, message, lparam) -> int:
        if code >= 0:
            data = ctypes.cast(lparam, ctypes.POINTER(KeyboardLlHookStruct)).contents
            name = VK_NAMES.get(data.vkCode)
            if name is None:
                name = self._name_from_vk(data.vkCode)
            if name:
                name = name.upper()
                if name in self.configured_keys and self.recording and not self.paused:
                    allowed = self.is_foreground_mumu()
                    timestamp_ns = time.monotonic_ns()
                    if message in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        with self._lock:
                            if name not in self._held_keys:
                                self._held_keys.add(name)
                                self._key_down_ns[name] = timestamp_ns
                        self._enqueue(InputEvent(
                            timestamp_ns=timestamp_ns,
                            kind="key_down",
                            source="keyboard",
                            name=name,
                            scan_code=data.scanCode,
                            foreground_allowed=allowed,
                        ))
                    elif message in (WM_KEYUP, WM_SYSKEYUP):
                        with self._lock:
                            down_ns = self._key_down_ns.pop(name, None)
                            self._held_keys.discard(name)
                        hold_ms = None
                        if down_ns is not None:
                            hold_ms = (timestamp_ns - down_ns) / 1_000_000.0
                        self._enqueue(InputEvent(
                            timestamp_ns=timestamp_ns,
                            kind="key_up",
                            source="keyboard",
                            name=name,
                            scan_code=data.scanCode,
                            hold_duration_ms=hold_ms,
                            foreground_allowed=allowed,
                        ))
        return ctypes.windll.user32.CallNextHookExW(
            self._keyboard_hook, code, message, lparam
        )

    def _mouse_callback(self, code, message, lparam) -> int:
        if code >= 0:
            mouse_name = None
            kind = None
            if message == WM_LBUTTONDOWN:
                mouse_name, kind = "left", "mouse_down"
            elif message == WM_LBUTTONUP:
                mouse_name, kind = "left", "mouse_up"
            elif message == WM_RBUTTONDOWN:
                mouse_name, kind = "right", "mouse_down"
            elif message == WM_RBUTTONUP:
                mouse_name, kind = "right", "mouse_up"
            elif message == WM_MBUTTONDOWN:
                mouse_name, kind = "middle", "mouse_down"
            elif message == WM_MBUTTONUP:
                mouse_name, kind = "middle", "mouse_up"
            if (
                mouse_name in self.mouse_buttons
                and kind is not None
                and self.recording
                and not self.paused
            ):
                data = ctypes.cast(lparam, ctypes.POINTER(MouseLlHookStruct)).contents
                timestamp_ns = time.monotonic_ns()
                hold_ms = None
                if kind == "mouse_down":
                    self._mouse_down_ns[mouse_name] = timestamp_ns
                elif kind == "mouse_up":
                    down_ns = self._mouse_down_ns.pop(mouse_name, None)
                    if down_ns is not None:
                        hold_ms = (timestamp_ns - down_ns) / 1_000_000.0
                self._enqueue(InputEvent(
                    timestamp_ns=timestamp_ns,
                    kind=kind,
                    source="mouse",
                    name=mouse_name,
                    foreground_allowed=self.is_foreground_mumu(),
                    hold_duration_ms=hold_ms,
                ))
        return ctypes.windll.user32.CallNextHookExW(
            self._mouse_hook, code, message, lparam
        )

    @staticmethod
    def _name_from_vk(vk_code: int) -> str | None:
        if 0x30 <= vk_code <= 0x39:
            return chr(vk_code)
        if 0x41 <= vk_code <= 0x5A:
            return chr(vk_code)
        if vk_code == 0x20:
            return "SPACE"
        if vk_code == 0x0D:
            return "ENTER"
        if vk_code == 0x1B:
            return "ESC"
        return None
