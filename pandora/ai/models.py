from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass(frozen=True)
class Position:
    x: float
    y: float
    map_id: str | None = None


@dataclass(frozen=True)
class WorldObject:
    kind: str
    position: Position
    confidence: float
    track_id: str | None = None
    bbox: tuple[int, int, int, int] | None = None


@dataclass
class WorldSnapshot:
    timestamp: float
    position: Position | None = None
    objects: tuple[WorldObject, ...] = ()
    map_id: str | None = None
    blocked: bool = False


@dataclass(frozen=True)
class MovementAction:
    kind: str
    target: Position
    reason: str


@dataclass(frozen=True)
class MovementPlan:
    route: tuple[Position, ...]
    actions: tuple[MovementAction, ...] = ()
    estimated_seconds: float | None = None


@dataclass(frozen=True)
class StrategyPlan:
    area_id: str
    target_kind: str
    route_name: str
    reason: str
