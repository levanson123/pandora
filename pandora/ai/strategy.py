from __future__ import annotations

from typing import Iterable

from .models import StrategyPlan
from .world_state import WorldState


class StrategyPlanner:
    """Selects navigation areas and farm targets, not combat skills or combos."""

    name = "StrategyPlanner"

    def __init__(self, world_state: WorldState):
        self.world_state = world_state

    def choose_farm_strategy(
        self,
        area_options: Iterable[str],
        target_kind: str,
    ) -> StrategyPlan | None:
        areas = [area for area in area_options if area]
        if not areas:
            return None
        selected = areas[0]
        return StrategyPlan(
            area_id=selected,
            target_kind=target_kind,
            route_name=f"learned-or-default:{selected}",
            reason="First available configured area; no learning result may override this.",
        )

    def status(self) -> dict:
        return {
            "name": self.name,
            "status": "READY",
            "combat_planning": False,
        }
