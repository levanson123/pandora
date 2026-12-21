# Pandora AI Module List

## Runtime modules

| Module | File | Purpose |
|---|---|---|
| Capture Provider | `pandora/capture.py` | ADB and Windows frame capture |
| Capture Monitor | `pandora/monitor.py` | FPS, latency, frozen frame and frame health |
| ADB/MuMu Discovery | `pandora/discovery.py` | Emulator, ADB executable and device discovery |
| HTTP Core | `pandora/core.py` | State, API, capture, control and safety coordination |
| Dashboard GUI | `pandora/gui.py` | Desktop monitoring and real control commands |
| Stress Runner | `pandora/stress.py` | Capture stress and report generation |

## AI navigation modules

| Module | File | Purpose | Current status |
|---|---|---|---|
| Vision AI | `pandora/ai/vision.py` | Recognize character, map, mobs, Bosses, items and obstacles | Interface only |
| World State | `pandora/ai/world_state.py` | Maintain timestamped world position and object state | Implemented store |
| Movement Planner | `pandora/ai/movement.py` | Route and movement-direction planning | Scaffold |
| Strategy Planner | `pandora/ai/strategy.py` | Farm area, target area and route selection | Scaffold |
| Learning Engine | `pandora/ai/learning.py` | Persist route, stuck and farm outcome observations | Implemented storage |
| Input Controller | `pandora/ai/input_controller.py` | Single controlled gateway for all emulator input | Implemented safety gate |
| Input Recorder | `pandora/recording/input_recorder.py` | Windows low-level keyboard/mouse event recording in MuMu foreground | Implemented |
| Frame Recorder | `pandora/recording/frame_recorder.py` | Independent configured-FPS frame capture and metadata queue | Implemented |
| Frame/Input Synchronizer | `pandora/recording/synchronizer.py` | Monotonic timestamp alignment and held-key state | Implemented |
| Dataset Manager | `pandora/recording/dataset_manager.py` | Session manifest, frames, pause/resume, delete and export | Implemented |
| Data Quality Checker | `pandora/recording/quality_checker.py` | Missing, frozen, dropped and timestamp quality report | Implemented |
| Learning Pipeline | `pandora/recording/learning_pipeline.py` | Prepare quality-approved imitation samples only | Implemented preparation |

## Removed architecture responsibility

There is no CombatPlanner module and none will be added. There is no skill-selection,
combo, attack-target or monster-control module under another name.
