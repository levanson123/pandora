from __future__ import annotations

import io
import ctypes
import hashlib
import queue
import random
import socket
import struct
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from ctypes import wintypes
from pathlib import Path

from .discovery import load_config


class Frame:
    def __init__(
        self,
        data: bytes,
        provider: str,
        timestamp: float,
        timings: dict | None = None,
        image_format: str = "encoded",
        width: int | None = None,
        height: int | None = None,
    ):
        self.data = data
        self.provider = provider
        self.timestamp = timestamp
        self.digest = hashlib.sha256(data).hexdigest()
        self.timings = timings or {}
        self.size_bytes = len(data)
        self.image_format = image_format
        self.width = width
        self.height = height
        if self.width is None and data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
            self.width, self.height = struct.unpack_from(">II", data, 16)

    def to_png_bytes(self) -> bytes:
        if self.image_format != "rgb24":
            return self.data
        if self.width is None or self.height is None:
            raise ValueError("RGB frame dimensions are required for PNG encoding")
        from PIL import Image

        image = Image.frombytes("RGB", (self.width, self.height), self.data)
        output = io.BytesIO()
        image.save(output, format="PNG", compress_level=1)
        return output.getvalue()


class CaptureProvider(ABC):
    name = "base"

    @abstractmethod
    def capture(self) -> Frame | None:
        pass

    @abstractmethod
    def reconnect(self) -> bool:
        pass

    def close(self) -> None:
        pass


class AdbCapture(CaptureProvider):
    name = "adb"

    def __init__(self, device: str | None = None, adb_path: str | None = None):
        self.device = device
        configured = load_config()
        self.adb_path = adb_path or configured.get("adb_path") or "adb"
        self.resolution = None
        self._input_lock = threading.Lock()
        self._active_swipe: subprocess.Popen | None = None
        self._active_swipe_end: tuple[int, int] | None = None

    def _adb(self, *args: str, timeout: float = 8.0) -> bytes:
        command = [self.adb_path]
        if self.device:
            command += ["-s", self.device]
        command += list(args)
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, check=False)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
        return result.stdout

    def reconnect(self) -> bool:
        try:
            devices = subprocess.run(
                [self.adb_path, "devices"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=8,
                check=False,
            )
            if devices.returncode != 0:
                return False
            if self.device and self.device.startswith("127.0.0.1:"):
                connected = subprocess.run(
                    [self.adb_path, "connect", self.device],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=8,
                    check=False,
                )
                if connected.returncode != 0:
                    return False
            result = subprocess.run(
                [self.adb_path, "devices"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=8,
                check=False,
            )
            output = result.stdout.decode("utf-8", "replace")
            if self.device:
                for line in output.splitlines()[1:]:
                    fields = line.strip().split()
                    if fields and fields[0] == self.device:
                        return len(fields) > 1 and fields[1] == "device"
            return any(
                line.strip() and not line.startswith("List of devices")
                for line in output.splitlines()
            )
        except (OSError, subprocess.TimeoutExpired, RuntimeError):
            return False

    def get_resolution(self) -> str | None:
        if self.resolution:
            return self.resolution
        try:
            output = self._adb("shell", "wm", "size").decode("utf-8", "replace").strip()
            if ":" in output:
                self.resolution = output.rsplit(":", 1)[1].strip()
            return self.resolution
        except (OSError, subprocess.TimeoutExpired, RuntimeError):
            return None

    def send_tap(self, x: int, y: int) -> bool:
        try:
            self._adb("shell", "input", "tap", str(x), str(y), timeout=5)
            return True
        except (OSError, subprocess.TimeoutExpired, RuntimeError):
            return False

    def send_swipe(self, x1: int, y1: int, x2: int, y2: int,
                   duration_ms: int, cancelled: threading.Event | None = None) -> bool:
        if cancelled is not None and cancelled.is_set():
            return False
        command = [self.adb_path]
        if self.device:
            command += ["-s", self.device]
        command += [
            "shell", "input", "swipe",
            str(x1), str(y1), str(x2), str(y2), str(duration_ms),
        ]
        with self._input_lock:
            if self._active_swipe is not None and self._active_swipe.poll() is None:
                return False
            try:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError:
                return False
            self._active_swipe = process
            self._active_swipe_end = (x2, y2)
        if cancelled is not None and cancelled.is_set():
            self.cancel_swipe()
            return False
        try:
            process.communicate(timeout=duration_ms / 1000.0 + 5.0)
            return process.returncode == 0
        except subprocess.TimeoutExpired:
            self.cancel_swipe()
            return False
        finally:
            with self._input_lock:
                if self._active_swipe is process:
                    self._active_swipe = None
                    self._active_swipe_end = None

    def cancel_swipe(self) -> bool:
        with self._input_lock:
            process = self._active_swipe
            end_point = self._active_swipe_end
        if process is None or process.poll() is not None:
            return True
        try:
            process.terminate()
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
                process.wait(timeout=1.0)
            except (OSError, subprocess.TimeoutExpired):
                return False
        except OSError:
            return False
        if end_point is not None:
            try:
                self._adb(
                    "shell",
                    "input",
                    "motionevent",
                    "CANCEL",
                    str(end_point[0]),
                    str(end_point[1]),
                    timeout=3.0,
                )
            except (OSError, subprocess.TimeoutExpired, RuntimeError):
                return False
        return True

    def capture(self) -> Frame | None:
        capture_started = time.perf_counter()
        try:
            data = self._adb("exec-out", "screencap", "-p")
            if len(data) < 100:
                return None
            elapsed_ms = (time.perf_counter() - capture_started) * 1000.0
            return Frame(
                data,
                self.name,
                time.time(),
                timings={
                    "capture_ms": elapsed_ms,
                    "transport_ms": elapsed_ms,
                    "png_bytes": len(data),
                },
            )
        except (OSError, subprocess.TimeoutExpired, RuntimeError):
            return None


class ScrcpyServerCapture(CaptureProvider):
    name = "scrcpy-server"
    server_version = "5.1"
    device_server_path = "/data/local/tmp/scrcpy-server-v5.1.jar"

    def __init__(self, device: str | None = None, adb_path: str | None = None):
        configured = load_config()
        self.adb_fallback = AdbCapture(device, adb_path)
        self.adb_path = self.adb_fallback.adb_path
        self.device = device or configured.get("device")
        self.server_path = (
            Path(__file__).resolve().parents[1]
            / "tools"
            / "scrcpy-v5.1"
            / "scrcpy-win64-v5.1"
            / "scrcpy-server"
        )
        self._frames: queue.Queue = queue.Queue(maxsize=1)
        self._socket: socket.socket | None = None
        self._server_process: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._reader_error: str | None = None
        self._active_source = "scrcpy-server"
        self._scid: str | None = None
        self._forward: str | None = None
        self._closed = False
        self.error: str | None = None
        self.cleanup_warning: str | None = None

    @property
    def stream_healthy(self) -> bool:
        return (
            self._active_source == "scrcpy-server"
            and self._socket is not None
            and self._reader_thread is not None
            and self._reader_thread.is_alive()
            and self._reader_error is None
        )

    def _adb(self, *args: str, timeout: float = 15) -> bytes:
        command = [self.adb_path]
        if self.device:
            command.extend(["-s", self.device])
        result = subprocess.run(
            command + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            detail = (result.stderr + result.stdout).decode("utf-8", "replace").strip()
            raise RuntimeError(f"adb {' '.join(args)} failed: {detail}")
        return result.stdout

    def _start_stream(self) -> bool:
        if self._closed:
            return False
        try:
            if not self.server_path.is_file():
                raise FileNotFoundError(f"scrcpy-server not found: {self.server_path}")
            if not self.device:
                raise RuntimeError("No ADB device selected for scrcpy-server capture")
            self._adb("push", str(self.server_path), self.device_server_path)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            self._scid = f"{random.SystemRandom().getrandbits(31):08x}"
            self._forward = f"tcp:{port}"
            self._adb(
                "forward",
                self._forward,
                f"localabstract:scrcpy_{self._scid}",
            )
            server_command = [
                self.adb_path,
                "-s",
                self.device,
                "shell",
                f"CLASSPATH={self.device_server_path}",
                "app_process",
                "/",
                "com.genymobile.scrcpy.Server",
                self.server_version,
                f"scid={self._scid}",
                "tunnel_forward=true",
                "audio=false",
                "control=false",
                "raw_stream=true",
                "max_fps=30",
            ]
            self._server_process = subprocess.Popen(
                server_command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(2)
            if self._server_process.poll() is not None:
                raise RuntimeError(
                    f"scrcpy server adb shell exited with code {self._server_process.returncode}"
                )
            connection = socket.create_connection(("127.0.0.1", port), timeout=5)
            connection.settimeout(1)
            self._socket = connection
            self._reader_error = None
            self._reader_thread = threading.Thread(
                target=self._read_stream,
                name="pandora-scrcpy-h264",
                daemon=True,
            )
            self._reader_thread.start()
            self._active_source = self.name
            self.error = None
            return True
        except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self._stop_stream()
            return False

    def _read_stream(self) -> None:
        try:
            import av

            decoder = av.CodecContext.create("h264", "r")
            while self._socket is not None:
                try:
                    data = self._socket.recv(256 * 1024)
                except socket.timeout:
                    continue
                if not data:
                    raise RuntimeError("scrcpy-server video socket closed")
                for packet in decoder.parse(data):
                    for frame in decoder.decode(packet):
                        if self._frames.full():
                            try:
                                self._frames.get_nowait()
                            except queue.Empty:
                                pass
                        try:
                            self._frames.put_nowait(frame)
                        except queue.Full:
                            pass
            for frame in decoder.decode(None):
                if self._frames.full():
                    try:
                        self._frames.get_nowait()
                    except queue.Empty:
                        pass
                try:
                    self._frames.put_nowait(frame)
                except queue.Full:
                    pass
        except Exception as exc:
            self._reader_error = f"{type(exc).__name__}: {exc}"

    def _stop_stream(self) -> None:
        connection, self._socket = self._socket, None
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2)
        self._reader_thread = None
        process, self._server_process = self._server_process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        if self._scid and self.device:
            try:
                process_list = self._adb("shell", "ps", "-A", "-o", "PID,ARGS").decode(
                    "utf-8", "replace"
                )
                for line in process_list.splitlines():
                    if self._scid in line:
                        fields = line.strip().split(None, 1)
                        if fields and fields[0].isdigit():
                            self._adb("shell", "kill", fields[0])
            except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
                self.cleanup_warning = f"Could not stop scrcpy-server process: {exc}"
        if self._forward:
            try:
                self._adb("forward", "--remove", self._forward)
            except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
                self.cleanup_warning = f"Could not remove ADB forward: {exc}"
        self._scid = None
        self._forward = None
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                break

    def capture(self) -> Frame | None:
        if self._closed:
            return None
        if self._active_source == "adb":
            return self.adb_fallback.capture()
        if self._socket is None and not self._start_stream():
            self._active_source = "adb"
            return self.adb_fallback.capture()
        if self._reader_error:
            self.error = self._reader_error
            self._active_source = "adb"
            self._stop_stream()
            return self.adb_fallback.capture()

        started = time.perf_counter()
        try:
            frame = self._frames.get(timeout=1.0)
        except queue.Empty:
            if self._reader_error:
                self.error = self._reader_error
                self._active_source = "adb"
                self._stop_stream()
                return self.adb_fallback.capture()
            if self._server_process is not None and self._server_process.poll() is not None:
                self.error = "scrcpy-server adb shell process exited"
                self._active_source = "adb"
                self._stop_stream()
                return self.adb_fallback.capture()
            return None

        decode_started = time.perf_counter()
        rgb = frame.to_ndarray(format="rgb24")
        decode_ms = (time.perf_counter() - decode_started) * 1000.0
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return Frame(
            rgb.tobytes(),
            self.name,
            time.time(),
            timings={
                "capture_ms": elapsed_ms,
                "decode_ms": decode_ms,
                "raw_rgb_bytes": rgb.nbytes,
            },
            image_format="rgb24",
            width=frame.width,
            height=frame.height,
        )

    def reconnect(self) -> bool:
        if self._closed:
            return False
        self._stop_stream()
        if self._start_stream():
            self._active_source = self.name
            return True
        self._active_source = "adb"
        return self.adb_fallback.reconnect()

    def close(self) -> None:
        self._closed = True
        self._stop_stream()

    def send_tap(self, x: int, y: int) -> bool:
        return self.adb_fallback.send_tap(x, y)

    def send_swipe(self, x1: int, y1: int, x2: int, y2: int,
                   duration_ms: int, cancelled: threading.Event | None = None) -> bool:
        return self.adb_fallback.send_swipe(
            x1, y1, x2, y2, duration_ms, cancelled
        )

    def cancel_swipe(self) -> bool:
        return self.adb_fallback.cancel_swipe()

    def get_resolution(self) -> str | None:
        return self.adb_fallback.get_resolution()


def _find_mumu_window() -> int | None:
    EnumWindows = ctypes.windll.user32.EnumWindows
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    GetWindowText = ctypes.windll.user32.GetWindowTextW
    GetWindowTextLength = ctypes.windll.user32.GetWindowTextLengthW
    IsWindow = ctypes.windll.user32.IsWindow

    found = None

    def callback(hwnd, _):
        nonlocal found
        if not IsWindow(hwnd):
            return True
        length = GetWindowTextLength(hwnd)
        if length == 0:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        GetWindowText(hwnd, title, length + 1)
        lowered = title.value.lower()
        if "mumu" in lowered or "nox" in lowered:
            found = hwnd
            return False
        return True

    EnumWindows(EnumWindowsProc(callback), 0)
    return found


class WindowsWindowCapture(CaptureProvider):
    name = "windows"

    def reconnect(self) -> bool:
        return _find_mumu_window() is not None

    def capture(self) -> Frame | None:
        hwnd = _find_mumu_window()
        if not hwnd:
            return None

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        if user32.IsIconic(hwnd):
            return None

        rect = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return None

        hdc_window = user32.GetDC(hwnd)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
        bitmap = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
        gdi32.SelectObject(hdc_mem, bitmap)
        if not gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_window, 0, 0, 0x00CC0020):
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hwnd, hdc_window)
            return None

        class BitmapInfoHeader(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BitmapInfo(ctypes.Structure):
            _fields_ = [("bmiHeader", BitmapInfoHeader), ("bmiColors", ctypes.c_uint32 * 3)]

        bmi = BitmapInfo()
        bmi.bmiHeader.biSize = ctypes.sizeof(BitmapInfoHeader)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        pixels = ctypes.create_string_buffer(width * height * 4)
        result = gdi32.GetDIBits(hdc_mem, bitmap, 0, height, pixels, ctypes.byref(bmi),
                                 0)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hwnd, hdc_window)

        if result == 0:
            return None
        bgra = pixels.raw
        rgb = bytearray(width * height * 3)
        for index in range(width * height):
            source = index * 4
            target = index * 3
            rgb[target] = bgra[source + 2]
            rgb[target + 1] = bgra[source + 1]
            rgb[target + 2] = bgra[source]
        return Frame(
            bytes(rgb),
            self.name,
            time.time(),
            image_format="rgb24",
            width=width,
            height=height,
        )
