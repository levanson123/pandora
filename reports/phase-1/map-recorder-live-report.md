# Pandora Phase 1 - Map Recorder Live Report

Date: 2026-12-21

## Scope

This report covers the implementation and one real MuMu standing-frame
validation. It does not claim movement tracking because the required physical
multi-direction movement test could not be observed in this turn.

## Implementation

- Added temporal minimap player tracking in `pandora/ai/vision.py`.
- Added `MapJourneyRecorder` in `pandora/recording/map_recorder.py`.
- Added Core APIs:
  - `POST /map/start`
  - `POST /map/stop`
  - `GET /map/status`
  - `GET /map/sessions`
  - `POST /map/sessions/{name}/export`
  - `DELETE /map/sessions/{name}`
- Added Map Journey Recorder controls and status to the existing GUI dashboard.
- Automatic mode starts a new map session as soon as Vision detects a minimap
  after entering gameplay. A session continues recording LOST samples until stopped.
- Sessions store `manifest.json`, `samples.jsonl`, minimap crops and export ZIP.
- No input command or combat behavior was added.

## Real MuMu Standing Validation

Live session: `mumu-standing-phase1`

- Duration: 10.156 seconds
- Sampling: 3 Hz
- Samples: 14
- TRACKING: 0
- LOST: 14
- Total displacement: 0 px
- Marker candidates: no minimap player marker confirmed
- Monster/icon misclassification: none confirmed as player in this session

The live debug frame shows the Sa Mạc menu/map screen, not a gameplay screen
with the minimap panel. Therefore the recorder correctly returned LOST instead
of inventing a player coordinate.

Evidence:

- Session: `datasets/maps/mumu-standing-phase1/`
- Manifest: `datasets/maps/mumu-standing-phase1/manifest.json`
- Samples: `datasets/maps/mumu-standing-phase1/samples.jsonl`
- Debug frame: `datasets/maps/mumu-standing-phase1/live-debug.png`
- Export: `datasets/exports/mumu-standing-phase1.zip`

## Acceptance Assessment

| Acceptance item | Result |
|---|---|
| Correct player marker | NOT VERIFIED - no validated movement sample |
| Tracking sample count | 14 live samples, 0 tracked |
| LOST sample count | 14 |
| Monster/icon misclassification | Not observed in the standing session; no claims beyond evidence |
| Replayable data | PASS - manifest, JSONL and debug/export files exist |
| Real MuMu evidence | PASS - live standing evidence exists |
| Real movement in multiple directions | NOT IMPLEMENTED / NOT TESTED |
| Marker near monster/icon | NOT IMPLEMENTED / NOT TESTED |
| Marker occlusion/loss | NOT IMPLEMENTED / NOT TESTED |

## Known Limitations

- Marker tracking is only tested in live standing/menu conditions, not during
  character movement.
- The current minimap test is layout/color dependent and is not a world model.
- Displacement is measured only in minimap pixel coordinates.
- No world-coordinate map is created.
- Obstacle and map-boundary tracking remains NOT IMPLEMENTED.
- No movement input is generated from Map Recorder.
