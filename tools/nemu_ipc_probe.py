from __future__ import annotations

import ctypes
import json
import statistics
import time
from pathlib import Path

from PIL import Image


DLL_PATH = Path(
    r"C:\Program Files\Netease\MuMuPlayer\nx_main\sdk\external_renderer_ipc.dll"
)
NEMU_FOLDER = r"C:\Program Files\Netease\MuMuPlayer"
SERIAL = "127.0.0.1:16384"
INSTANCE_ID = 0
DISPLAY_ID = 0
FRAME_COUNT = 100


def serial_to_instance_id(serial: str) -> int | None:
    try:
        port = int(serial.split(":")[1])
    except (IndexError, ValueError):
        return None
    index, offset = divmod(port - 16384 + 16, 32)
    offset -= 16
    if 0 <= index < 32 and offset in (-2, -1, 0, 1, 2):
        return index
    return None


def capture_100() -> dict:
    result = {
        "serial": SERIAL,
        "predicted_instance_id": serial_to_instance_id(SERIAL),
        "display_id": DISPLAY_ID,
        "dll_path": str(DLL_PATH),
        "nemu_folder": NEMU_FOLDER,
        "status": "FAIL",
    }
    if not DLL_PATH.is_file():
        result["error"] = "external_renderer_ipc.dll not found"
        return result
    if serial_to_instance_id(SERIAL) != INSTANCE_ID:
        result["error"] = "Serial does not match probe instance id"
        return result

    try:
        lib = ctypes.CDLL(str(DLL_PATH))
    except OSError as exc:
        result["error"] = f"Could not load DLL: {exc}"
        return result

    try:
        nemu_connect = lib.nemu_connect
        nemu_disconnect = lib.nemu_disconnect
        nemu_capture_display = lib.nemu_capture_display
    except AttributeError as exc:
        result["error"] = f"Required IPC export missing: {exc}"
        return result

    nemu_connect.argtypes = [ctypes.c_char_p, ctypes.c_int]
    nemu_connect.restype = ctypes.c_int
    nemu_disconnect.argtypes = [ctypes.c_int]
    nemu_disconnect.restype = ctypes.c_int
    nemu_capture_display.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ubyte),
    ]
    nemu_capture_display.restype = ctypes.c_int

    connect_id = nemu_connect(
        NEMU_FOLDER.encode("utf-8"),
        INSTANCE_ID,
    )
    result["connect_id"] = connect_id
    if connect_id == 0:
        result["error"] = "nemu_connect returned 0; wrong instance path or emulator not running"
        return result

    try:
        width = ctypes.c_int(0)
        height = ctypes.c_int(0)
        ret = nemu_capture_display(
            connect_id,
            DISPLAY_ID,
            0,
            ctypes.byref(width),
            ctypes.byref(height),
            None,
        )
        if ret > 0:
            result["error"] = f"nemu_capture_display resolution call returned {ret}"
            return result

        image_width = width.value
        image_height = height.value
        if image_width <= 0 or image_height <= 0:
            result["error"] = "Nemu IPC returned invalid resolution"
            return result

        buffer_length = image_width * image_height * 4
        frame_times = []
        capture_latencies_ms = []
        digests = []
        last_buffer = None

        for _ in range(FRAME_COUNT):
            started = time.perf_counter()
            buffer = (ctypes.c_ubyte * buffer_length)()
            capture_width = ctypes.c_int(image_width)
            capture_height = ctypes.c_int(image_height)
            ret = nemu_capture_display(
                connect_id,
                DISPLAY_ID,
                buffer_length,
                ctypes.byref(capture_width),
                ctypes.byref(capture_height),
                buffer,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if ret > 0:
                result["error"] = f"nemu_capture_display frame call returned {ret}"
                result["frames_captured"] = len(frame_times)
                return result

            frame_times.append(time.perf_counter())
            capture_latencies_ms.append(elapsed_ms)
            last_buffer = bytes(buffer)

            import hashlib
            digests.append(hashlib.sha256(last_buffer).hexdigest())

        intervals = [
            frame_times[index] - frame_times[index - 1]
            for index in range(1, len(frame_times))
        ]
        fps = 1.0 / statistics.mean(intervals) if intervals else 0.0

        result["status"] = "PASS" if fps >= 15.0 else "FAIL_FPS"
        result["width"] = capture_width.value
        result["height"] = capture_height.value
        result["frames_captured"] = len(frame_times)
        result["fps"] = round(fps, 2)
        result["latency_ms_avg"] = round(statistics.mean(capture_latencies_ms), 2)
        result["latency_ms_p50"] = round(statistics.median(capture_latencies_ms), 2)
        result["latency_ms_p95"] = round(sorted(capture_latencies_ms)[94], 2)
        result["unique_frame_count"] = len(set(digests))

        if last_buffer is not None:
            rgba = Image.frombytes(
                "RGBA",
                (capture_width.value, capture_height.value),
                last_buffer,
                "raw",
                "RGBA",
                0,
                1,
            )
            candidates = []
            candidates.append(("raw", rgba.convert("RGB")))
            candidates.append(("vertical_flip", rgba.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert("RGB")))
            candidates.append(("rgb_swap", rgba.convert("RGB")))

            reports_dir = Path("reports/nemu-ipc")
            reports_dir.mkdir(parents=True, exist_ok=True)

            saved = []
            for name, image in candidates:
                path = reports_dir / f"nemu-ipc-{name}.png"
                image.save(path)
                saved.append(str(path))
            result["image_candidates"] = saved
            result["selected_image"] = str(reports_dir / "nemu-ipc-vertical_flip.png")
    finally:
        nemu_disconnect(connect_id)

    return result


def main() -> int:
    report = capture_100()
    report_dir = Path("reports/nemu-ipc")
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "nemu-ipc-probe.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report: {report_path}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
