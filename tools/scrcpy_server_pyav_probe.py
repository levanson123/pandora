from __future__ import annotations

import argparse
import hashlib
import json
import queue
import random
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import av


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "tools" / "scrcpy-v5.1" / "scrcpy-win64-v5.1" / "scrcpy-server"
ADB = ROOT / "tools" / "scrcpy-v5.1" / "scrcpy-win64-v5.1" / "adb.exe"
OUTPUT_DIR = ROOT / "reports" / "scrcpy-server-live"
DEVICE_PATH = "/data/local/tmp/scrcpy-server-v5.1.jar"
SERVER_VERSION = "5.1"


def adb_run(serial: str, *args: str, timeout: float = 15) -> bytes:
    result = subprocess.run(
        [str(ADB), "-s", serial, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        detail = (result.stderr + result.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"adb {' '.join(args)} failed: {detail}")
    return result.stdout


class LatestFrameDecoder:
    def __init__(self, stream: socket.socket):
        self.stream = stream
        self.decoder = av.CodecContext.create("h264", "r")
        self.parser = self.decoder.parse
        self.frames: queue.Queue[tuple[object, float, str]] = queue.Queue(maxsize=1)
        self.error: str | None = None
        self.done = threading.Event()
        self.received_bytes = 0
        self.parsed_packets = 0
        self.decoded_count = 0
        self.unique_count = 0
        self.last_digest: str | None = None
        self.dropped_count = 0
        self.last_frame = None
        self.last_frame_at: float | None = None
        self.stream_closed = False
        self._lock = threading.Lock()
        self.thread = threading.Thread(target=self._read_decode, name="scrcpy-h264-reader", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _publish(self, frame) -> None:
        rgb = frame.to_ndarray(format="rgb24")
        digest = hashlib.sha256(rgb.tobytes()).hexdigest()
        timestamp = time.monotonic()
        with self._lock:
            self.decoded_count += 1
            if digest != self.last_digest:
                self.unique_count += 1
                self.last_digest = digest
            self.last_frame = frame
            self.last_frame_at = timestamp
        if self.frames.full():
            try:
                self.frames.get_nowait()
                self.dropped_count += 1
            except queue.Empty:
                pass
        try:
            self.frames.put_nowait((frame, timestamp, digest))
        except queue.Full:
            self.dropped_count += 1

    def _read_decode(self) -> None:
        try:
            while True:
                data = self.stream.recv(256 * 1024)
                if not data:
                    self.stream_closed = True
                    break
                self.received_bytes += len(data)
                for packet in self.parser(data):
                    self.parsed_packets += 1
                    for frame in self.decoder.decode(packet):
                        self._publish(frame)
            for packet in self.parser(b""):
                self.parsed_packets += 1
                for frame in self.decoder.decode(packet):
                    self._publish(frame)
            for frame in self.decoder.decode(None):
                self._publish(frame)
        except (OSError, av.FFmpegError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.done.set()

    def save_latest(self, path: Path) -> dict | None:
        with self._lock:
            frame = self.last_frame
            captured_at = self.last_frame_at
        if frame is None:
            return None
        frame.to_image().save(path, format="PNG")
        rgb = frame.to_ndarray(format="rgb24")
        return {
            "width": frame.width,
            "height": frame.height,
            "sha256_rgb": hashlib.sha256(rgb.tobytes()).hexdigest(),
            "last_frame_monotonic": captured_at,
        }


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def run_probe(serial: str, duration: float) -> dict:
    if not SERVER.is_file() or not ADB.is_file():
        raise FileNotFoundError(f"Required scrcpy server or adb executable missing: {SERVER}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    port = find_free_port()
    scid = f"{random.SystemRandom().getrandbits(31):08x}"
    log_path = OUTPUT_DIR / "server.log"
    image_path = OUTPUT_DIR / "live-frame.png"
    forward = f"tcp:{port}"
    server_process: subprocess.Popen | None = None
    stream: socket.socket | None = None
    report: dict = {
        "status": "FAIL",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "serial": serial,
        "scrcpy_version": SERVER_VERSION,
        "server_sha256": hashlib.sha256(SERVER.read_bytes()).hexdigest(),
        "adb_executable": str(ADB),
        "duration_requested_seconds": duration,
        "capture_method": "scrcpy-server app_process over adb forward; raw H.264 socket; PyAV",
        "protocol_reference": "https://github.com/Genymobile/scrcpy/blob/v5.1/doc/develop.md",
        "adb_forward": f"tcp:{port} localabstract:scrcpy_{scid}",
        "server_arguments": [
            f"CLASSPATH={DEVICE_PATH} app_process / com.genymobile.scrcpy.Server {SERVER_VERSION}",
            f"scid={scid}",
            "tunnel_forward=true",
            "audio=false",
            "control=false",
            "raw_stream=true",
            "max_fps=30",
        ],
        "latency": "chưa đo",
        "latency_method": (
            "No device capture wall-clock timestamps are present in raw_stream; "
            "end-to-end latency is therefore chưa đo."
        ),
    }

    try:
        adb_run(serial, "push", str(SERVER), DEVICE_PATH)
        adb_run(serial, "forward", forward, f"localabstract:scrcpy_{scid}")
        server_args = [
            str(ADB), "-s", serial, "shell",
            f"CLASSPATH={DEVICE_PATH}",
            "app_process", "/", "com.genymobile.scrcpy.Server", SERVER_VERSION,
            f"scid={scid}",
            "tunnel_forward=true",
            "audio=false",
            "control=false",
            "raw_stream=true",
            "max_fps=30",
        ]
        log_file = log_path.open("wb")
        server_process = subprocess.Popen(
            server_args,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )

        time.sleep(2)
        if server_process.poll() is not None:
            raise RuntimeError(
                f"scrcpy server adb shell exited before connect with code {server_process.returncode}"
            )

        connect_deadline = time.monotonic() + 20
        while time.monotonic() < connect_deadline:
            if server_process.poll() is not None:
                raise RuntimeError(f"scrcpy server adb shell exited with code {server_process.returncode}")
            try:
                stream = socket.create_connection(("127.0.0.1", port), timeout=1)
                stream.settimeout(5)
                break
            except (ConnectionRefusedError, socket.timeout, OSError):
                time.sleep(0.2)
        if stream is None:
            raise TimeoutError("Timed out connecting to forwarded scrcpy-server socket")

        decoder = LatestFrameDecoder(stream)
        decoder.start()
        started = time.monotonic()
        deadline = started + duration
        frame_times: list[float] = []
        latest = None
        while time.monotonic() < deadline:
            try:
                latest = decoder.frames.get(timeout=min(0.5, max(0.01, deadline - time.monotonic())))
                frame_times.append(latest[1])
            except queue.Empty:
                if decoder.done.is_set():
                    if server_process.poll() is not None:
                        report["server_exit_code"] = server_process.returncode
                    report["stream_closed_early"] = True
                    break
        elapsed = time.monotonic() - started
        last = decoder.save_latest(image_path)
        report.update({
            "elapsed_seconds": round(elapsed, 3),
            "decoded_frames": decoder.decoded_count,
            "received_bytes": decoder.received_bytes,
            "parsed_packets": decoder.parsed_packets,
            "unique_frames": decoder.unique_count,
            "latest_only_queue_dropped_frames": decoder.dropped_count,
            "delivered_fps": round(len(frame_times) / elapsed, 2) if elapsed else 0,
            "decoder_output_fps": round(decoder.decoded_count / elapsed, 2) if elapsed else 0,
            "frame_size": (
                f"{last['width']}x{last['height']}" if last else None
            ),
            "saved_frame": str(image_path),
            "saved_frame_sha256_rgb": last["sha256_rgb"] if last else None,
            "stream_error": decoder.error,
            "stream_closed": decoder.stream_closed,
            "server_exit_code": server_process.poll() if server_process else None,
            "status": (
                "PASS"
                if elapsed >= duration * 0.95
                and decoder.decoded_count > 0
                and (decoder.decoded_count / elapsed if elapsed else 0) >= 15
                and decoder.unique_count > 1
                and last is not None
                else "FAIL"
            ),
        })
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if stream is not None:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            stream.close()
        if server_process is not None and server_process.poll() is None:
            server_process.terminate()
            try:
                server_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server_process.kill()
                server_process.wait(timeout=3)
        try:
            # Kill only the server instance started by this probe, identified by its unique scid.
            if "scid" in locals():
                process_list = adb_run(serial, "shell", "ps", "-A", "-o", "PID,ARGS").decode(
                    "utf-8", "replace"
                )
                for line in process_list.splitlines():
                    if scid in line:
                        fields = line.strip().split(None, 1)
                        if fields and fields[0].isdigit():
                            adb_run(serial, "shell", "kill", fields[0])
        except Exception as exc:
            report["cleanup_warning"] = f"{type(exc).__name__}: {exc}"
        try:
            adb_run(serial, "forward", "--remove", forward)
        except Exception as exc:
            report["forward_cleanup_warning"] = f"{type(exc).__name__}: {exc}"
        if "log_file" in locals():
            log_file.close()

    if log_path.is_file():
        report["server_log_tail"] = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    report["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    json_path = OUTPUT_DIR / "live-probe.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe scrcpy-server raw H.264 with PyAV")
    parser.add_argument("--serial", default="127.0.0.1:16384")
    parser.add_argument("--duration", type=float, default=30)
    args = parser.parse_args()
    result = run_probe(args.serial, args.duration)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
