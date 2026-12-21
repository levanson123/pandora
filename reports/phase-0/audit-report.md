# Pandora Phase 0 Audit Report

Audit date: 2026-12-21
Scope: documentation, code, tests, configuration, scripts, and live smoke tests.
Result: audit only; no implementation code was modified.

## Executive Summary

- Unit baseline: **38 tests passed**.
- A live MuMu/ADB environment was available. Core received real frames at 1920x1080.
- Core startup, status, manual mode, emergency stop, recording, quality check, and export worked in the live smoke test.
- Remaining blockers are concentrated in stale device/status caching, emulator selection ambiguity, cross-provider resolution consistency, and packaging/startup assumptions.
- The test suite does not cover real disconnect/reconnect, wrong-emulator selection, GUI hide/restore, or all live capture providers.

## Module Status Matrix

| Module | Code exists | Real operation | Findings | Severity |
|---|---|---|---|---|
| Core startup/HTTP | Yes | Live smoke verified | Core starts, status and HTTP API work. `start` hardcodes port 8765 and PID-file behavior is weakly validated. | MEDIUM |
| Core/GUI separation | Yes | Partially verified | GUI close is `withdraw`, not process stop. Polling is resilient for offline Core, but status/frames can remain stale and reconnect behavior is not verified. | MEDIUM |
| ADB/MuMu discovery | Yes | Verified with live MuMu | Finds ADB and live devices, but all `device` serials are treated equally and MuMu instance detection includes unrelated MuMu helper processes. | HIGH |
| ADB reconnect | Yes | Unit coverage only | `AdbCapture.reconnect()` only runs `adb devices`; it does not re-run a configured serial connect or update selected state. | HIGH |
| Capture: ADB | Yes | Verified live | Received 1920x1080 PNG frames, 2 FPS and 925 KB-890 KB frame size; measured latency varied 0.485-0.781 s. | MEDIUM |
| Capture: scrcpy | Yes | Implemented, live reports exist but not re-verified | Stream/fallback exists, but monitor reconnection logic and reader failures need separate live recovery tests. | HIGH |
| Capture: Windows | Partially | Unit/implementation only | GDI capture exists, but minimized windows are rejected and frame data is not a proper encoded PNG format. | MEDIUM |
| Frame health monitor | Yes | Live freeze/fresh behavior verified partly | Fresh frame and freeze fields work. Device/status refresh and provider reconnection are not integrated into the monitor. | HIGH |
| Input Controller | Yes | Verified live | Manual mode and emergency stop worked; `tap(1,1)` was accepted and the active state gated input. | MEDIUM |
| Tap/Swipe/WASD | Yes | Partially verified | Tap and emergency stop were live-tested. Swipe, WASD, cancellation timing and input under disconnect need dedicated live tests. | HIGH |
| Recording | Yes | Verified live | 3-second session saved 4 valid frames with 3 duplicates skipped, no failures or mismatches. | LOW |
| Recording quality | Yes | Verified live | Generated `quality.json`, marked session usable and counted valid samples correctly. | LOW |
| Export/delete/list | Yes | Export/list verified | `/sessions` listed sessions and `/sessions/{name}/export` produced a ZIP. Delete API exists but was not smoke-tested. | MEDIUM |
| GUI dashboard | Yes | Code/partial live environment | Real status and frame polling exist; no fake data is used. Full Tkinter live interaction was not executed. | MEDIUM |
| GUI close behavior | Yes | Implemented as hide | WM close calls `withdraw()` and poll loop stops; closing does not stop Core. This matches the architecture. | LOW |
| Dataset/YOLO | Yes | Unit verified | Annotation and YOLO serialization tests pass. Session annotation and export integration were not live-verified. | MEDIUM |
| Vision AI | Scaffold only | Explicitly not implemented | `VisionAI.recognize()` raises `NotImplementedError`; status is correctly `MODULE_NOT_IMPLEMENTED`. | EXPECTED |
| World/Movement/Strategy | Scaffold/store | Tests passed | No real world inference or combat behavior; status is honest. | EXPECTED |
| Packaging/startup | Implemented, broken | Failed initial setup | Editable install fails in setuptools discovery because `datasets/` and `reports/` are discovered as top-level packages. | HIGH |

Status vocabulary:
- **IMPLEMENTED AND VERIFIED**: passes unit and live evidence.
- **IMPLEMENTED BUT BROKEN**: implemented but a confirmed defect prevents correct operation.
- **PARTIALLY IMPLEMENTED**: works in one provider/path or lacks required live verification.
- **SCAFFOLD ONLY**: interface/store/placeholder with no real phase behavior.
- **NOT IMPLEMENTED**: intentionally absent.

## Live Evidence

### Discovery

- ADB executable: `C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe`
- ADB version: 1.0.41
- Ports discovered: 5555, 7555, 16384
- Live serials: 127.0.0.1:16384, 127.0.0.1:5555, 127.0.0.1:7555, emulator-5554
- MuMu processes were running.

This proves multi-device ambiguity: a core process can find more than one valid-looking Android serial on the same environment.

### Capture and Core

Live Core start used:

```powershell
python -m pandora core --provider adb --device 127.0.0.1:16384
```

Observed:

- frame resolution: 1920x1080
- live FPS: 2
- capture/transport latency: 485 ms to 781 ms
- frame size: 925402 bytes to 890978 bytes
- no capture error
- unique live frames increased over time

Also observed an inconsistent status:

- `frame_resolution`: 1920x1080
- `device_resolution`: 1080x1920

### Recording

The 3-second live session:

- session name: `session-1797860076`
- frame FPS: 2
- saved: 4
- capture attempts: 7
- duplicates skipped: 3
- capture failures: 0
- resolution mismatches: 0
- quality: usable
- export: `datasets\exports\session-1797860076.zip`

Core status changed to offline after `/stop`, confirming stop/shutdown for the smoke instance.

### Unit Baseline

Initial environment had missing dependencies. After creating `.venv` and installing dependencies:

- `38 passed in 4.17s`
- dependencies: psutil, Pillow, PyAV, pytest
- baseline suite did not require emulator/device state.

## Confirmed Defects

### P0-1. Emulator selection may choose a wrong device

- Files: `pandora/core.py`, `pandora/discovery.py`
- Functions: `PandoraCore._make_capture_provider`, `detect_adb_devices`, `detect_mumu_instances`
- Cause: `_make_capture_provider` automatically selects the first serial with status `device`; it does not confirm that serial belongs to the intended MuMu instance or instance ID.
- Live reproduction: discovery returned four live serials simultaneously. Live Core was started only by explicitly specifying 127.0.0.1:16384.
- Impact: normal `python -m pandora core` or GUI/config can control the wrong emulator or physical device.
- Suggested fix: introduce explicit MuMu instance-to-serial mapping, persist a chosen serial, and reject ambiguous/multi-device auto selection unless only one exact MuMu serial remains.
- Required tests: MuMu 12 + emulator-5554/5555/16384; no emulator; two MuMu instances; stale/changed serial.

### P0-2. Device and MuMu status cache is stale

- Files: `pandora/core.py`
- Functions: `PandoraCore.status`, `PandoraCore.__init__`, `/configure`
- Cause: `_device_cache`, `_mumu_cache`, `_resolution_cache`, and `_adb_version_cache` are initialized once. `/status` returns `_device_cache` and `_mumu_cache` instead of refreshing discovery.
- Reproduction: disconnect or close MuMu after Core starts; status can continue showing old device/process status until a provider is reconfigured.
- Impact: GUI reports false connected/disconnected state and can permit/deny input based on stale data.
- Suggested fix: refresh discovery at a bounded interval or inside `/status`; make status/device cache updates atomic.
- Required tests: disconnect adb, reconnect adb, close emulator, start emulator, unauthorized/offline serial transitions.

### P0-3. ADB reconnect does not reconnect a network serial

- Files: `pandora/capture.py`, `pandora/discovery.py`
- Functions: `AdbCapture.reconnect`, `connect_device`
- Cause: `reconnect()` calls `adb devices`; it never calls `adb connect 127.0.0.1:<port>`.
- Reproduction: stop the network ADB endpoint, then restart it. Capture returns no frame and reconnect only reports whether `adb devices` itself works.
- Impact: Core may remain captured-failed forever even though a valid configured port could be reconnected.
- Suggested fix: reconnect should prefer configured device serial/port and call `adb connect`; bounded retry must refresh device status.
- Required tests: unplug/stop emulator server, restart, verify automatic recovery and no wrong-device takeover.

### P1-1. Resolution fields disagree

- Files: `pandora/capture.py`, `pandora/core.py`
- Functions: `AdbCapture.get_resolution`, `PandoraCore.status`
- Cause: `wm size` reported 1080x1920 while live `screencap` frame metadata reported 1920x1080. Status merges the two into different fields.
- Live evidence: exact mismatch above.
- Impact: preview/input coordinate mapping can be inconsistent if callers use the wrong resolution.
- Suggested fix: derive screen resolution exclusively from real captured frame; use ADB WM size only as a fallback diagnostic.
- Required tests: portrait and landscape emulator rotations; virtual-resolution scaling; 1280x720 and 1920x1080.

### P1-2. Scrcpy monitor reconnection branch is ineffective for some failures

- Files: `pandora/monitor.py`, `pandora/capture.py`
- Functions: `CaptureMonitor.loop`, `ScrcpyServerCapture.stream_healthy`, `reconnect`
- Cause: `if getattr(self.provider, "stream_healthy", False):` evaluates the property result. For a scrcpy provider this can make the branch skip the bounded ADB reconnect block.
- Reproduction: force scrcpy socket/reader failure while `_frames` returns no frame, then observe provider transitions.
- Impact: stream failure may stop capture or remain in an unhealthy state instead of controlled fallback/reconnect.
- Suggested fix: centralize provider health/reconnect in CaptureMonitor with explicit `stream_healthy` and `reconnect` semantics.
- Required tests: scrcpy server crash, socket close, reader decoder failure, server restart, ADB fallback.

### P1-3. Windows capture frame format is inconsistent

- Files: `pandora/capture.py`
- Functions: `WindowsWindowCapture.capture`, `Frame.to_png_bytes`
- Cause: Windows provider returns a raw DIB header plus pixels as `image_format="encoded"` and Frame data does not start with PNG. `to_png_bytes()` therefore returns invalid PNG-like bytes rather than encoding RGB/BMP.
- Reproduction: select `--provider windows`, receive a frame, and call `/frame` or recording writer.
- Impact: preview and recording can save/serve unusable frame bytes.
- Suggested fix: add explicit BGRA/RGB conversion and always produce PNG or consistently store RGB with width/height.
- Required tests: windowed, fullscreen, minimized, occluded and DPI-scaled MuMu.

### P1-4. Editable install fails because setuptools package discovery is broad

- Files: `pyproject.toml`
- Cause: flat-layout discovery sees `pandora`, `datasets`, and `reports` as top-level packages.
- Reproduction: `python -m pip install -e .`
- Impact: run instructions may depend on manually-created environments and repository-local dependencies.
- Suggested fix: configure setuptools to include only `pandora*`, or move runtime code to `src/`.
- Required tests: clean Python 3.11/3.12 venv, editable install, script entrypoint and CLI smoke.

### P1-5. Manual-mode status can be misleading after Core/GUI state changes

- Files: `pandora/core.py`, `pandora/ui/pages/dashboard.py`
- Functions: `PandoraCore.status`, `DashboardPage.set_status`
- Cause: GUI and Core cache status independently. It has no explicit heartbeat/epoch to prove `/frame` and `/status` belong to the same sample.
- Reproduction: kill Core without starting a new instance; GUI should show offline only after its poll interval. During split-second windows, stale status and frame can coexist.
- Impact: Core loss may show stale live controls briefly; reconnect after core restart is not explicitly synchronized.
- Suggested fix: add poll generation/timestamps and server heartbeat; invalidate frame/action buttons immediately on timeout.
- Required tests: kill Core, restart Core with new PID, GUI remains open; close GUI, confirm Core stays running.

### P1-6. `/stop` handling may shut down HTTP before the response completes

- Files: `pandora/core.py`
- Functions: `Handler.do_POST(/stop)`, `start`
- Cause: monitor stops and HTTP server is scheduled for shutdown from a worker thread immediately after `send_json`.
- Reproduction: call `/stop` repeatedly or during a slow client response.
- Impact: callers may receive connection interruption or an incomplete stop acknowledgement.
- Suggested fix: perform a two-phase stop: set state, ack, then shutdown server from a single lifecycle thread; ensure PID file cleanup exactly once.
- Required tests: repeated stop, stop while capture thread is active, stop while GUI poll is connected.

### P2-1. Discovery includes unrelated MuMu helper processes

- Files: `pandora/discovery.py`
- Function: `detect_mumu_instances`
- Cause: process matching on broad markers like `mumu`, `mumu*`, and `mumuserver` may report helper services and crashpads rather than only emulator windows/instances.
- Impact: GUI reports "MuMu process running" even if no game/emulator instance is usable.
- Suggested fix: correlate main emulator executable/window title/ADB serial, and distinguish service/helper from instance.
- Required tests: MuMu services with no instance; no MuMu with unrelated process names; one/two instances.

### P2-2. Recording quality checker has a quality consistency issue in edge sessions

- Files: `pandora/recording/frame_recorder.py`, `pandora/recording/quality_checker.py`
- Functions: `_capture_loop`, `check_session`
- Cause: frozen/duplicate frames are not written, but quality records may include non-frame metadata. The live 3-second test passed. Old smoke sessions show `rejected` with incomplete fields, which should be inspected after Phase 0.5.
- Impact: quality interpretation depends on session generation date and missing manifest fields.
- Suggested fix: define and validate a schema; reject old/incomplete sessions explicitly rather than producing ambiguous quality.
- Required tests: interrupted session, pause/resume, duplicate-only session, missing frame file, corrupt frames.jsonl.

### P2-3. Package scripts rely on `.venv` existing

- Files: `run_pandora_gui.cmd`, `run_pandora_gui_1280.cmd`, `run_pandora_gui_1366.cmd`
- Cause: scripts activate `.venv` but do not create/validate it or give a clear dependency error.
- Impact: clean machines can fail before CLI starts.
- Suggested fix: startup wrapper checks `.venv\Scripts\python.exe`, dependencies and Core reachability, and prints actionable output.
- Required tests: no `.venv`, wrong Python, missing package, Core offline.

## Verified Test Matrix

| Area | Unit test | Live smoke | Result |
|---|---|---|---|
| Core status/API | Not dedicated | `/status`, `/stop` | VERIFIED |
| ADB discovery | `test_discovery.py` | live `pandora discover` | PARTIAL: live discovery works, multi-device selection broken |
| Capture: ADB | `test_monitor.py` | 1920x1080 live frames | VERIFIED |
| Capture freeze | `test_monitor.py` | live freeze not forced | UNIT VERIFIED; LIVE NOT VERIFIED |
| Capture scrcpy | `test_monitor.py` | reports exist only | PARTIAL |
| Capture Windows | none | not live-tested | NOT VERIFIED |
| Input emergency stop | `test_ai_architecture.py` | live API | VERIFIED |
| Tap | `test_ai_architecture.py` | live 1,1 | VERIFIED |
| Swipe | unit mock only | not live-tested | NOT VERIFIED |
| WASD | input recorder tests | not live-tested | NOT VERIFIED |
| MANUAL mode | unit/GUI logic | live `/control/manual` | VERIFIED |
| Recording | `test_recording.py` | live 3-second session | VERIFIED |
| Quality check | `test_recording.py` | live quality.json | VERIFIED |
| Export/delete | `test_recording.py` | export verified; delete not live-tested | PARTIAL |
| GUI buttons | `test_ui.py` | Tkinter shell not launched interactively | NOT VERIFIED |
| GUI offline behavior | `test_ui.py` | not interactive | PARTIAL |
| Vision | `test_ai_architecture.py` | explicit no implementation | SCAFFOLD ONLY |

## Required Before Moving to Phase 0.2

1. Confirm an explicit emulator/ADB selection policy for MuMu.
2. Implement live device and process cache refresh.
3. Make ADB reconnect actually call `adb connect` for a lost TCP serial.
4. Use captured-frame resolution as the authoritative resolution.
5. Re-test scrcpy reconnect/fallback and Windows capture with real samples.
6. Add integration tests for no device, wrong device, disconnect/reconnect, stale frame and emergency stop.

No code was changed outside `.gitignore` during this audit. The generated live session and report files are runtime data and should remain excluded except for this audit report.
