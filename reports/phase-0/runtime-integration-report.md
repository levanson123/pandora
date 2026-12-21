# Pandora Phase 0 Runtime Integration Report

Date: 2026-12-21

## Environment

- Runner: project `.venv`
- Python: 3.12.10
- ADB: `C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe`
- Device: `127.0.0.1:16384`
- Core: `python -m pandora core --provider adb --device 127.0.0.1:16384`

## Validation Results

| Check | Result | Evidence |
|---|---|---|
| Unit suite | PASS | 40 tests passed |
| Packaging editable install | PASS | `pip install -e . --no-deps` completed |
| Dependency consistency | PASS | `pip check`: no broken requirements |
| MuMu/ADB discovery | PASS | Live MuMu processes and 4 device serials found |
| Real capture | PASS | 1920x1080, 807 KB at measured smoke point |
| Capture health | PASS | `running=true`, `control_enabled=true`, no capture error |
| Live Vision observation | PASS | ACTIVE; brightness, stddev, edge density and motion score returned |
| World State | PASS | ACTIVE; `map_id=OBSERVED_FRAME`; timestamp and object count updated |
| Movement Planner | PASS | Configured navigation destination produced a real route/plan |
| Manual mode | PASS | Core entered `MANUAL` with a fresh frame |
| Emergency Stop | PASS | State became `EMERGENCY_STOPPED`, then released to `STOPPED` |
| Recording | PASS | 6 saved frames, 0 failures, 0 mismatches, 0 duplicates |
| Quality check | PASS | 6 valid samples; `usable_for_training=true` |
| Export | PASS | `datasets\exports\session-1797860615.zip` |
| GUI startup | PASS | Started with project `.venv`; process remained usable |

## Pipeline Evidence

The live Core reported:

- Vision: `ACTIVE`
- World State: `ACTIVE`
- `map_id`: `OBSERVED_FRAME`
- Resolution: `1920x1080`
- Brightness: `89.8913`
- Brightness stddev: `40.2871`
- Edge density: `0.1739`
- Motion score: `0.0204`
- Navigation destination: `(100, 100)`
- Movement plan route: `(100, 100)`

No character/obstacle detector or combat planner was claimed. Vision currently
provides real frame observations (resolution, brightness, edge density and
motion) without synthetic detections. Character recognition and map coordinates
still require a real detector/model and are not fabricated by this integration.

## Recording Evidence

Session: `session-1797860615`

- Frame FPS: 2
- Frame count: 6
- Capture attempts: 6
- Duplicate frames: 0
- Capture failures: 0
- Resolution mismatches: 0
- Dropped frames: 0
- Quality: usable

## Safety

- Input remains gated through `InputController`.
- Manual mode requires a connected device and fresh frame.
- Emergency Stop blocks input and resets control to `STOPPED`.
- No combat, skill, combo or target logic was added.
- No automated gameplay input was enabled.
