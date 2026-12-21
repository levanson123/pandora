# Pandora Real-Game Vision Report

Date: 2026-12-21
Frame source: live MuMu ADB capture at 1920x1080
Frame tested: `reports/phase-0/vision-samples/frame-1.png`
Live debug frame: `reports/phase-0/vision-samples/frame-debug-live.png`

## Implemented Real Detections

| Detection | Result on live MuMu frame | Confidence | Bounding box / position | Status |
|---|---|---:|---|---|
| Minimap | Detected from the top-right green/blue UI region | 0.82 | (1497,59,346,205) | VERIFIED ON REAL FRAME |
| Player scene candidate | Detected the cyan/white player character region | 0.85 | (1084,534,104,107) | VERIFIED AS A CANDIDATE |
| Relevant red marker candidate | Detected red/near-red gameplay/UI markers | 0.585-0.683 | Multiple boxes, including (1767,307,32,32) | PARTIAL / CANDIDATE |
| Frame dimensions and motion | Real frame resolution and frame-to-frame motion | 0.1114 live motion | 1920x1080 | VERIFIED |

The live debug frame visually confirms the player scene candidate around the
cyan/white character. The minimap box covers the real top-right minimap panel.

## Connected State

The live `/vision/status` endpoint reported:

- Vision status: `ACTIVE`
- World State: `ACTIVE`
- World State object count: real detected objects
- Player position: scene candidate at (1136.0, 587.5) on the live frame
- Map ID: `MINIMAP_DETECTED`
- Obstacles: `NOT_IMPLEMENTED`
- Game map boundary outside minimap: `MINIMAP_BOUNDS_ONLY`

## Detection Method

- OpenCV HSV color segmentation
- Connected-component analysis
- Layout-relative minimap ROI
- Circularity/aspect filtering for player-marker candidates
- Confidence based on size, aspect, position and color coverage
- Frame diff/motion score on real consecutive frames

No synthetic positions or fake objects are emitted. If a candidate cannot pass
layout, color and shape checks, it is omitted.

## Limits and False Positives

### Player scene candidate

- This is a game-specific heuristic based on cyan/white character colors.
- It can confuse other cyan UI effects or characters.
- It does not know the character identity or a canonical world coordinate.
- It must not be sent to movement input until stronger tracking is verified.

### Player minimap marker

- Detection logic exists for a circular cyan minimap component.
- It was not present in the live debug sample enough to pass the stricter checks.
- It is not currently accepted as a world coordinate.

### Minimap

- Detection works for the observed 1920x1080 layout and panel colors.
- Other resolutions, UI themes or map visibility can fail.
- The minimap bounding box is UI-only; it is not an obstacle map.

### Red game markers

- Candidate boxes include quest markers and notifications.
- They are not classified as NPC, enemy, boss or item.
- Orange/red UI can create false positives.

### Obstacles and map boundaries

- NOT IMPLEMENTED.
- Generic edge contours are not sufficient evidence of a traversable boundary.
- No fabricated obstacle/grid map is emitted.

### Boss/mob/item identity

- NOT IMPLEMENTED.
- Requires labeled real images or a trained detector with evaluation evidence.

## Tests

- Unit suite: 41 tests passing.
- Solid-color negative test: no minimap/object detections.
- Real frame test: fixture `tests/fixtures/real-mumu-frame.png`.
- Live frame test: `/vision/status` and `/frame/debug` on MuMu ADB capture.

## Safety

- Detection results are observation-only.
- No combat, skill, combo or target planner was added.
- No Vision result bypasses `InputController`.
- No movement action is generated from these detections.
- Emergency Stop remains the existing safety gate.
