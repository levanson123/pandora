from __future__ import annotations

from .models import MovementPlan, Position
from .world_state import WorldState


class MovementPlanner:
    """Plans navigation routes. It does not select skills or combat actions."""

    name = "MovementPlanner"

    def __init__(self, world_state: WorldState):
        self.world_state = world_state

    def plan_route(self, destination: Position) -> MovementPlan:
        snapshot = self.world_state.current()
        origin = snapshot.position if snapshot is not None else None
        route = (origin, destination) if origin is not None else (destination,)
        if origin is None:
            return MovementPlan(
                route=route,
                estimated_seconds=None,
            )
        from .models import MovementAction

        action = MovementAction(
            kind="navigate",
            target=destination,
            reason="World State destination route; no combat action is generated.",
        )
        distance = ((destination.x - origin.x) ** 2 + (destination.y - origin.y) ** 2) ** 0.5
        return MovementPlan(
            route=route,
            actions=(action,),
            estimated_seconds=distance / 100.0,
        )

    def status(self) -> dict:
        return {
            "name": self.name,
            "status": "READY",
            "combat_planning": False,
        }
