from __future__ import annotations

from threading import Event, Lock


class InputController:
    """Only input gateway for emulator actions."""

    def __init__(self, adb_capture=None):
        self.adb_capture = adb_capture
        self._emergency_stopped = False
        self._emergency_event = Event()
        self._lock = Lock()
        self._action_lock = Lock()

    def set_adb_capture(self, adb_capture) -> None:
        with self._lock:
            self.adb_capture = adb_capture

    def emergency_stop(self) -> bool:
        with self._lock:
            self._emergency_stopped = True
            self._emergency_event.set()
            provider = self.adb_capture
        cancel_swipe = getattr(provider, "cancel_swipe", None)
        return cancel_swipe() if cancel_swipe is not None else True

    def reset_emergency_stop(self) -> None:
        with self._lock:
            self._emergency_stopped = False
            self._emergency_event.clear()

    def is_emergency_stopped(self) -> bool:
        with self._lock:
            return self._emergency_stopped

    def tap(self, x: int, y: int) -> bool:
        with self._action_lock:
            with self._lock:
                if self._emergency_stopped:
                    return False
                provider = self.adb_capture
                if provider is None:
                    return False
                return provider.send_tap(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int,
              duration_ms: int) -> bool:
        with self._action_lock:
            with self._lock:
                if self._emergency_stopped:
                    return False
                provider = self.adb_capture
            send_swipe = getattr(provider, "send_swipe", None)
            if send_swipe is None:
                return False
            return send_swipe(
                x1, y1, x2, y2, duration_ms, self._emergency_event
            )

    def status(self) -> dict:
        return {
            "emergency_stopped": self.is_emergency_stopped(),
            "adb_connected": self.adb_capture is not None,
        }
