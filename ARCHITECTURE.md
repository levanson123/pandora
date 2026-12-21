# Pandora AI Architecture

## Mission

Pandora optimizes navigation and the overall play route. The game owns auto combat,
skill activation, combos and monster targeting. Pandora must not implement or rename
these responsibilities as a combat planner.

## Data flow

```text
+-------------------+       +----------------+
| Capture Provider  |------>| Vision AI      |
| ADB / Windows     |       | character/map  |
+-------------------+       | mobs/boss/items|
                            | obstacles      |
                            +-------+--------+
                                    |
                                    v
                            +---------------+
                            | World State   |
                            | positions     |
                            | world objects |
                            | blocked state |
                            +-------+-------+
                                    |
                      +-------------+-------------+
                      |                           |
                      v                           v
            +-----------------+         +------------------+
            | Strategy Planner|         | Movement Planner |
            | farm area       |         | routes/direction |
            | target area     |         | stuck avoidance  |
            +--------+--------+         +---------+--------+
                     |                            |
                     +-------------+--------------+
                                   v
                           +----------------+
                           | Learning Engine|
                           | travel times   |
                           | stuck events   |
                           | farm outcomes  |
                           +-------+--------+
                                   |
                                   v
                           +----------------+
                           | Input Controller
                           | emergency gate |
                           +-------+--------+
                                   |
                                   v
                             MuMu via ADB
```

## Responsibility boundaries

- Vision AI: observes and recognizes. It does not choose attacks or skills.
- World State: aggregates a timestamped, continuously refreshed view of the world.
- Strategy Planner: chooses farm areas, target areas and route strategy.
- Movement Planner: chooses movement direction and navigation routes.
- Learning Engine: records route and farm effectiveness for future strategy decisions.
- Input Controller: is the only component allowed to send emulator input.
- Emergency Stop: must block Input Controller operations before any movement command reaches ADB.
- Game auto-combat: remains entirely inside the game.

## Safety

No module may bypass `InputController`. Missing frames or an emergency stop must prevent
new input. Vision failures are reported as `MODULE_NOT_IMPLEMENTED` or a real error,
never as fabricated detections.
