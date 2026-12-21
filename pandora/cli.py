from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib import request

from .core import run_core
from .gui import run_gui
from .stress import run_stress
from .discovery import discover_adb, save_config, load_config, detect_mumu_instances, detect_adb_devices, discover_adb_ports, connect_device


def start_core(provider: str, device: str | None):
    pid_file = Path("pandora-core.pid")
    if pid_file.exists():
        print("Pandora core is already managed by PID file.")
        return 1
    command = [sys.executable, "-m", "pandora", "core", "--provider", provider]
    if device:
        command += ["--device", device]
    subprocess.Popen(command, cwd=str(Path.cwd()), creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    for _ in range(30):
        try:
            with request.urlopen("http://127.0.0.1:8765/status", timeout=0.5):
                print("Pandora core started.")
                return 0
        except Exception:
            time.sleep(0.1)
    print("Pandora core failed to start.")
    return 1


def stop_core():
    try:
        req = request.Request("http://127.0.0.1:8765/stop", data=b"{}", method="POST")
        with request.urlopen(req, timeout=3) as response:
            print(json.dumps(json.loads(response.read().decode("utf-8"))))
        return 0
    except Exception as exc:
        print(f"Pandora core is not reachable: {exc}")
        return 1


def status():
    try:
        with request.urlopen("http://127.0.0.1:8765/status", timeout=2) as response:
            print(json.dumps(json.loads(response.read().decode("utf-8")), ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"Pandora core is offline: {exc}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="pandora")
    sub = parser.add_subparsers(dest="command", required=True)

    core = sub.add_parser("core")
    core.add_argument("--host", default="127.0.0.1")
    core.add_argument("--port", type=int, default=8765)
    core.add_argument("--provider", choices=["adb", "scrcpy", "windows"], default="adb")
    core.add_argument("--device")
    core.add_argument("--adb-path")
    core.add_argument("--adb-port", type=int)

    sub.add_parser("gui")
    sub.add_parser("start")
    sub.add_parser("stop")
    sub.add_parser("status")

    stress = sub.add_parser("stress")
    stress.add_argument("--duration", type=float, default=300)
    stress.add_argument("--label", choices=["normal", "hide_gui", "minimize_mumu", "minimize_both", "stress_60m"], default="normal")
    stress.add_argument("--provider", choices=["adb", "windows"], default="adb")
    stress.add_argument("--device")
    stress.add_argument("--adb-path")

    discover = sub.add_parser("discover")
    discover.add_argument("--adb-path")
    discover.add_argument("--adb-port", type=int)
    discover.add_argument("--device")

    sub.add_parser("test-control")
    sub.add_parser("capture-report")

    args = parser.parse_args()
    if args.command == "core":
        run_core(args.host, args.port, args.provider, args.device, args.adb_path, args.adb_port)
        return 0
    if args.command == "gui":
        run_gui()
        return 0
    if args.command == "start":
        return start_core("adb", None)
    if args.command == "stop":
        return stop_core()
    if args.command == "status":
        return status()
    if args.command == "stress":
        return run_stress(args.duration, args.label, args.provider, args.device)
    if args.command == "discover":
        updates = {}
        if args.adb_path:
            updates["adb_path"] = args.adb_path
        if args.adb_port:
            updates["adb_port"] = args.adb_port
        if args.device:
            updates["device"] = args.device
        if updates:
            save_config(updates)
        config = load_config()
        adb_path = args.adb_path or config.get("adb_path") or discover_adb()
        from .discovery import adb_version
        result = {
            "adb_path": adb_path,
            "adb_version": adb_version(adb_path) if adb_path else None,
            "adb_port": config.get("adb_port"),
            "discovered_adb_ports": discover_adb_ports(adb_path) if adb_path else [],
            "mumu_instances": detect_mumu_instances(),
            "devices": detect_adb_devices(adb_path) if adb_path else [],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "test-control":
        try:
            req = request.Request(
                "http://127.0.0.1:8765/tap",
                data=json.dumps({"x": 1, "y": 1}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with request.urlopen(req, timeout=5) as response:
                result = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            result = {"sent": False, "error": str(exc)}
        report = {
            "started_at": datetime.now(timezone.utc).isoformat(),
            "test": "tap_1_1",
            "passed": bool(result.get("sent")),
            "result": result,
        }
        report_dir = Path("reports")
        report_dir.mkdir(parents=True, exist_ok=True)
        path = report_dir / f"control-{int(time.time())}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"Report: {path}")
        return 0 if report["passed"] else 1
    if args.command == "capture-report":
        try:
            with request.urlopen("http://127.0.0.1:8765/status", timeout=5) as response:
                status_data = json.loads(response.read().decode("utf-8"))
            with request.urlopen("http://127.0.0.1:8765/frame", timeout=5) as response:
                frame = json.loads(response.read().decode("utf-8"))
            report = {
                "started_at": datetime.now(timezone.utc).isoformat(),
                "test": "live_capture",
                "passed": bool(frame.get("png_base64")),
                "provider": frame.get("provider"),
                "frame_timestamp": frame.get("timestamp"),
                "frame_digest": frame.get("digest"),
                "fps": status_data.get("fps"),
                "latency_seconds": status_data.get("latency_seconds"),
                "resolution": status_data.get("screen_resolution"),
                "device_status": status_data.get("device_status"),
                "mumu_running": bool(status_data.get("mumu_instances")),
            }
        except Exception as exc:
            report = {
                "started_at": datetime.now(timezone.utc).isoformat(),
                "test": "live_capture",
                "passed": False,
                "error": str(exc),
            }
        report_dir = Path("reports")
        report_dir.mkdir(parents=True, exist_ok=True)
        path = report_dir / f"capture-{int(time.time())}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"Report: {path}")
        return 0 if report["passed"] else 1
    return 1
