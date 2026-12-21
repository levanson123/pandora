from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

from .capture import AdbCapture, WindowsWindowCapture
from .monitor import CaptureMonitor


SUPPORTED_SCENARIOS = {"normal", "hide_gui", "minimize_mumu", "minimize_both", "stress_60m"}


def run_stress(duration: float, label: str, provider_name: str = "adb", device: str | None = None):
    if label not in SUPPORTED_SCENARIOS:
        raise ValueError(f"Unsupported scenario: {label}")
    provider = AdbCapture(device) if provider_name == "adb" else WindowsWindowCapture()
    monitor = CaptureMonitor(provider)
    monitor.start()
    started = time.time()
    while time.time() - started < duration:
        time.sleep(1)

    monitor.stop()
    time.sleep(0.2)
    snapshot = monitor.snapshot()
    elapsed = time.time() - started
    repeated_ratio = 0.0
    if monitor.frame_count:
        repeated_ratio = 1.0 - (monitor.unique_frame_count / monitor.frame_count)

    passed = (
        monitor.frame_count > 0
        and snapshot["control_enabled"]
        and snapshot["error"] is None
        and snapshot["last_frame_age_seconds"] is not None
        and snapshot["last_frame_age_seconds"] < 5
    )
    report = {
        "scenario": label,
        "provider": provider_name,
        "started_at": datetime.fromtimestamp(started, timezone.utc).isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": elapsed,
        "passed": bool(passed),
        "reason": "all capture health checks passed" if passed else snapshot["error"] or "no frames received",
        "frame_count": monitor.frame_count,
        "unique_frame_count": monitor.unique_frame_count,
        "repeated_frame_ratio": repeated_ratio,
        "fps_average": monitor.frame_count / elapsed if elapsed else 0,
        "latency_seconds": snapshot["latency_seconds"],
        "cpu_percent": snapshot["cpu_percent"],
        "ram_mb": snapshot["ram_mb"],
        "limitations": [
            "Real GUI and MuMu window-minimize behavior requires this test to run interactively.",
            "Windows capture provider cannot capture a minimized window.",
        ],
    }

    report_dir = Path("reports")
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{label}-{int(started)}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report: {report_path}")
    return 0 if passed else 1
