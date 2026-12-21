from __future__ import annotations

import ctypes
import json
from pathlib import Path


dll_candidates = [
    Path(r"C:\Program Files\Netease\MuMuPlayer\nx_main\sdk\external_renderer_ipc.dll"),
    Path(r"C:\Program Files\Netease\MuMuPlayer\nx_device\15.0\shell\sdk\external_renderer_ipc.dll"),
]
folder_candidates = [
    r"C:\Program Files\Netease\MuMuPlayer",
    r"C:\Program Files\Netease\MuMuPlayer\nx_main",
    r"C:\Program Files\Netease\MuMuPlayer\nx_device\15.0",
]


def probe() -> dict:
    report = {
        "serial": "127.0.0.1:16384",
        "expected_instance_id": 0,
        "results": [],
        "status": "FAIL",
    }
    for dll in dll_candidates:
        if not dll.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(dll))
            connect = lib.nemu_connect
            disconnect = lib.nemu_disconnect
            connect.argtypes = [ctypes.c_char_p, ctypes.c_int]
            connect.restype = ctypes.c_int
            disconnect.argtypes = [ctypes.c_int]
            disconnect.restype = ctypes.c_int
        except (OSError, AttributeError) as exc:
            report["results"].append({
                "dll": str(dll),
                "error": str(exc),
            })
            continue

        for folder in folder_candidates:
            for instance_id in range(4):
                connect_id = connect(folder.encode("utf-8"), instance_id)
                if connect_id > 0:
                    disconnect(connect_id)
                    report["status"] = "FOUND"
                    report["results"].append({
                        "dll": str(dll),
                        "folder": folder,
                        "instance_id": instance_id,
                        "connect_id": connect_id,
                        "result": "SUCCESS",
                    })
                else:
                    report["results"].append({
                        "dll": str(dll),
                        "folder": folder,
                        "instance_id": instance_id,
                        "connect_id": connect_id,
                        "result": "FAILED",
                    })
    return report


def main() -> int:
    report = probe()
    report_dir = Path("reports/nemu-ipc")
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "nemu-ipc-connect-variants.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report: {path}")
    return 0 if report["status"] == "FOUND" else 1


if __name__ == "__main__":
    raise SystemExit(main())
