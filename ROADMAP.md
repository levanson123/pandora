# Pandora AI Roadmap

## Completed architecture foundations

- Independent AI/Core process and Tkinter dashboard direction.
- ADB discovery and MuMu/ADB status.
- Live capture health, FPS, latency and frozen-frame detection.
- Emergency Stop API and Input Controller safety gate.
- Module interfaces for Vision, World State, Movement Planner, Strategy Planner and Learning Engine.

## Next implementation phases

### 1. Vision integration

- Add real character and world-coordinate recognition.
- Detect map, mobs, Bosses, items and obstacles.
- Publish timestamped detections to World State.
- Preserve `MODULE_NOT_IMPLEMENTED` while no detector exists.

### 2. World State

- Track character position and map transitions.
- Track object position and confidence continuously.
- Detect stalled movement and blocked routes.
- Provide stale-data indicators.

### 3. Movement Planner

- Generate waypoints and movement directions.
- Recover from obstructed or repeatedly stuck routes.
- Combine real obstacle data with route history.
- Never implement combat, skill or combo decisions.

### 4. Strategy Planner

- Rank configured farm areas.
- Select targets and route strategies.
- Use Learning Engine outcomes without directly choosing combat actions.
- Preserve game-provided auto-combat behavior.

### 5. Learning Engine

- Store travel time by route.
- Store stuck duration and blocked locations.
- Store farm result summaries.
- Use only observed real results.

### 6. System integration

- Complete dark dashboard.
- Add real System Tray hide/show behavior.
- Synchronize GUI state after reopening.
- Add real logs and report export.
- Add interactive end-to-end tests for hide, restore and emergency stop.

## Explicit exclusions

The following are out of scope:

- CombatPlanner
- Auto skill selection
- Auto skill combos
- Monster attack targeting
- Enemy or Boss combat decisions
- Movement actions disguised as combat modules

The game is responsible for these behaviors.
