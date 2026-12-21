# Pandora AI - Background Core (Phase 1.5)

Phase 1.5 separates the AI control loop from the Tkinter GUI and adds capture health monitoring for MuMu Player.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pandora core --host 127.0.0.1 --port 8765
& .\.venv\Scripts\python.exe -m pandora gui
& .\.venv\Scripts\python.exe -m pandora stress --duration 300 --label normal
```

For the validated scrcpy-server live stream, start Core with:

```powershell
& .\.venv\Scripts\python.exe -m pandora core --provider scrcpy --device 127.0.0.1:16384
```

This uses the bundled scrcpy-server v5.1 directly through `app_process` and PyAV. ADB
screencap remains the fallback if the server stream fails. The 30-second live probe
decoded 486 unique 1920x1080 frames (16.20 FPS). The integrated Core then captured
174 unique 1920x1080 frames in 10.23 seconds (17.01 FPS; sampled capture-call mean
17.41 ms, p95 80.52 ms). End-to-end latency was not measured. See
`reports/scrcpy-server-live/live-probe.json`, `core-integration.json`, and `live-frame.png`.

The core owns capture and control. Closing or hiding the GUI does not stop the core. Use the GUI Stop button or:

```powershell
& .\.venv\Scripts\python.exe -m pandora stop
& .\.venv\Scripts\python.exe -m pandora status
```

## Safety

- A missing or frozen frame stops control actions.
- The core attempts a bounded ADB reconnection.
- Capture switching is disabled unless the provider is explicitly selected.
- The core does not claim full background support until real window-minimize tests pass.

## Manual control

Select **MANUAL MODE** before using the preview. Click the preview to tap; drag to issue a
bounded joystick swipe. Use **SET ATTACK** or **SET SKILL**, then click the corresponding
game button in the preview to calibrate its position. The **ATTACK** and **SKILL** buttons
tap those saved coordinates. **EMERGENCY STOP** blocks further input and cancels an active
swipe; releasing it requires confirmation. Manual input is rejected without a connected
device and a fresh frame. No automated gameplay or training is enabled.

## Phase 1.6 discovery

```powershell
& .\.venv\Scripts\python.exe -m pandora discover
& .\.venv\Scripts\python.exe -m pandora discover --adb-path "C:\path\to\adb.exe" --adb-port 16384
& .\.venv\Scripts\python.exe -m pandora test-control
```

ADB paths and manual ports are stored in `config.json`. The GUI provides executable selection,
manual port configuration, emulator instance selection, live capture, FPS, latency, resolution,
and device status.

## Reports

Stress runs write JSON reports under `reports/`, including timestamp, frame count, unique frames, FPS, latency, provider status, CPU/RAM and PASS/FAIL for a scenario.

## AI architecture

Pandora AI is a navigation and optimization system. The game retains responsibility for
automatic combat. Pandora does not build a combat planner, choose skills, execute combos,
or control attacks against monsters.

```text
Capture / ADB
     |
     v
Vision AI --> World State --> Strategy Planner --> Movement Planner
                                  |                     |
                                  v                     v
                           Learning Engine       Input Controller --> MuMu
                                                       ^
                                                       |
                                              Emergency Stop
```

### Active and planned modules

| Module | Responsibility | Status |
|---|---|---|
| Capture Provider | Screenshots and frame health | Implemented |
| MuMu/ADB Discovery | Emulator and device discovery | Implemented |
| World State | Continuous world snapshot and state | Scaffold implemented |
| Vision AI | Character, map, mobs, bosses and obstacles | Not implemented |
| Movement Planner | Route and movement-direction planning | Scaffold implemented |
| Strategy Planner | Farm area, target area and route selection | Scaffold implemented |
| Learning Engine | Route, travel-time, stuck and farm-result memory | Implemented storage |
| Input Controller | Sole gateway for emulator input | Implemented safety gate |

Movement direction and route actions pass through `InputController`. Emergency Stop blocks
input immediately. Vision has no fallback inference or simulated detections.

### Roadmap

See [ARCHITECTURE.md](./ARCHITECTURE.md), [ROADMAP.md](./ROADMAP.md), and
[MODULES.md](./MODULES.md).

## Player Behavior Recording

Use **START RECORDING** and **STOP & SAVE** in the Dashboard. Image recording samples the
Core's latest fresh capture at 2 FPS, requires a 1920x1080 frame, and omits consecutive
identical frames. It does not open keyboard/mouse hooks or send game input.

Sessions are written below `datasets/sessions/`. The manifest reports saved image count,
capture attempts, duplicate frames skipped, and capture errors. A failed or stale capture,
or a resolution change, is not saved as a valid image.

The recording API can select a supported sampling rate:

```json
{
  "fps": 2
}
```

Supported frame FPS: `1`, `2`, `5`, `10`. The Dashboard uses 2 FPS. Input hooks are
available only when an API caller explicitly sends `"record_inputs": true`.

Recording API:

```text
POST /recording/start
POST /recording/pause
POST /recording/resume
POST /recording/stop
POST /recording/save
GET  /recording/status
GET  /sessions
POST /sessions/{name}/export
DELETE /sessions/{name}
POST /recording/quality-check
```

Sessions are stored under `datasets/sessions/` with:

- `manifest.json`
- `frames.jsonl`
- `input_events.jsonl` only when explicitly requested with `record_inputs: true`
- `quality.json`
- `frames/*.png`
- optional `imitation_dataset.jsonl`

The learning pipeline only prepares quality-approved samples and does not claim a model
is trained or successful. Independent evaluation is required.

## Map Journey Recorder

Map Recorder is an observation-only capture mode. It writes 2-5 Hz timestamped
pixel samples, minimap crops and tracking state. It does not infer world coordinates,
send movement input or start combat.

Core API:

```text
POST /map/start
POST /map/stop
GET  /map/status
GET  /map/sessions
POST /map/sessions/{name}/export
DELETE /map/sessions/{name}
```

Session files are written below `datasets/maps/`:

```text
manifest.json
samples.jsonl
minimap/*.png
```

Tracking states are `TRACKING`, `ACQUIRING`, `LOST` or `IDLE`. Lost or missing
minimap markers are recorded with `x`, `y` and confidence set to null/zero.

## Vision AI and Debug

The live Vision module analyzes real 1920x1080 MuMu frames with OpenCV. It reports
minimap, minimap player-marker and scene-player candidates, plus relevant red game
markers. Confidence scores and bounding boxes are emitted through `/vision/status`
and World State.

Debug frames are available through `GET /frame/debug`. They contain real detection
boxes from the same captured frame and do not use synthetic detections.

Current limitations:

- Obstacles and map boundaries outside the minimap are not classified.
- Boss/mob/item identity requires trained YOLO or another labeled detector.
- A player scene/minimap candidate is a heuristic candidate, not a guarantee.
- Existing visual detections do not send movement or combat input.

## YOLO Annotation

Open **Dataset Manager**, select a recorded session, choose a class, and drag boxes around
objects. Labels save beside the session in `labels/<frame-name>.txt` using YOLO's
`class_id x_center y_center width height` format with normalized coordinates. `classes.txt`
records the class order: `boss_indicator`, `boss`, `post_boss_tower`.
Annotations do not start training.

## Control Center UI

Run the hybrid desktop dashboard:

```powershell
& .\.venv\Scripts\python.exe -m pandora core
& .\.venv\Scripts\python.exe -m pandora gui
```

UI-1 provides the dark Gaming/Professional shell, sidebar, topbar, real Core status cards,
live ADB game preview, bot control, performance status and recent activity. It uses existing
Core HTTP APIs only. Vision, System Tray and unimplemented sidebar pages are explicitly shown
as `NOT IMPLEMENTED`.
