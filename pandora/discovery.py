from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import psutil


CONFIG_PATH = Path("config.json")
PROCESS_NAMES = (
    "mumu",
    "mumuply",
    "mumuserver",
    "memu",
    "memuhyperv",
    "nemu",
)


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_config(updates: dict) -> dict:
    config = load_config()
    config.update(updates)
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return config


def discover_adb() -> str | None:
    config = load_config()
    configured = config.get("adb_path")
    if configured:
        path = Path(configured)
        if path.is_file():
            return str(path)

    candidates = []
    roots = [
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("LOCALAPPDATA"),
    ]
    for root in roots:
        if not root:
            continue
        base = Path(root)
        candidates += [
            base / "MuMu" / "MuMu Player 12" / "shell" / "adb.exe",
            base / "MuMu" / "MuMuPlayer" / "shell" / "adb.exe",
            base / "MuMu Player" / "MuMu Player 12" / "shell" / "adb.exe",
            base / "Netease" / "MuMuPlayer" / "shell" / "adb.exe",
            base / "Netease" / "MuMuPlayer-12.0" / "shell" / "adb.exe",
            base / "Netease" / "MuMuPlayer-12.0" / "nx_main" / "adb.exe",
            base / "Netease" / "MuMuPlayer" / "nx_main" / "adb.exe",
            base / "Netease" / "MuMuPlayer" / "nx_device" / "adb.exe",
            base / "Netease" / "MuMuPlayer" / "nx_main" / "adb" / "adb.exe",
            base / "Netease" / "MuMuPlayer" / "nx_device" / "15.0" / "shell" / "adb.exe",
            base / "Microvirt" / "MEmu" / "adb.exe",
        ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def adb_version(adb_path: str) -> str | None:
    if not adb_path or not Path(adb_path).is_file():
        return None
    try:
        result = subprocess.run([adb_path, "version"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=5, check=False)
        output = (result.stdout + result.stderr).decode("utf-8", "replace").strip()
        return output if result.returncode == 0 and output else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def detect_mumu_instances() -> list[dict]:
    instances = []
    seen = set()
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            exe = (proc.info.get("exe") or "").lower()
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()
            haystack = f"{name} {exe} {cmdline}"
            if any(marker in haystack for marker in PROCESS_NAMES):
                key = (proc.info["pid"], proc.info.get("name") or "")
                if key not in seen:
                    seen.add(key)
                    instances.append({
                        "pid": proc.info["pid"],
                        "process_name": proc.info.get("name") or "",
                        "exe": proc.info.get("exe") or "",
                        "running": True,
                    })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return instances


def detect_adb_devices(adb_path: str) -> list[dict]:
    if not adb_path:
        return []
    try:
        result = subprocess.run([adb_path, "devices", "-l"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    devices = []
    for line in result.stdout.decode("utf-8", "replace").splitlines()[1:]:
        parts = line.strip().split()
        if not parts:
            continue
        serial = parts[0]
        status = parts[1] if len(parts) > 1 else "disconnected"
        if status not in {"device", "offline", "unauthorized"}:
            status = "disconnected"
        details = " ".join(parts[2:])
        port = None
        if ":" in serial:
            try:
                port = int(serial.rsplit(":", 1)[1])
            except ValueError:
                pass
        devices.append({"serial": serial, "status": status, "port": port, "details": details})
    return devices


def connect_device(adb_path: str, port: int) -> dict:
    serial = f"127.0.0.1:{port}"
    if not adb_path:
        return {"serial": serial, "status": "disconnected", "port": port}
    try:
        result = subprocess.run([adb_path, "connect", serial], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=8, check=False)
        output = (result.stdout + result.stderr).decode("utf-8", "replace").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        output = str(exc)
    devices = detect_adb_devices(adb_path)
    match = next((item for item in devices if item["serial"] == serial), None)
    if match:
        return match
    return {"serial": serial, "status": "disconnected", "port": port, "details": output}


def select_mumu_device(adb_path: str) -> str | None:
    devices = detect_adb_devices(adb_path)
    ready = [item for item in devices if item["status"] == "device"]
    if not ready:
        return None
    priority_ports = (16384, 7555, 5555)
    by_port = {item["port"]: item["serial"] for item in ready if item["port"] is not None}
    for port in priority_ports:
        if port in by_port:
            return by_port[port]
    if len(ready) == 1:
        return ready[0]["serial"]
    return None


def discover_adb_ports(adb_path: str) -> list[int]:
    if not adb_path:
        return []
    candidates = [16384, 16416, 7555, 5555, 62001]
    found = []
    existing = detect_adb_devices(adb_path)
    for device in existing:
        if device.get("port") is not None:
            found.append(device["port"])
    for port in candidates:
        if port in found:
            continue
        connection = connect_device(adb_path, port)
        if connection["status"] == "device":
            found.append(port)
    return sorted(set(found))
