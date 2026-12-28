"""Plain data types exchanged between the engine worker and the Qt main thread."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class EngineFrame:
    generation: int
    tick: int
    coord_time_s: float
    dt_core: float
    time_scale: float
    paused: bool
    state: Dict[str, Any]
    derived: Dict[str, Any]
    events: List[Dict[str, Any]] = field(default_factory=list)
    ticks_advanced: int = 0
    interp_fraction: float = 0.0
    wall_time: float = 0.0
    rtt_ms: float = 0.0
    notification_events: List[Dict[str, Any]] = field(default_factory=list)