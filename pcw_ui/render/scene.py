"""Viewport backend abstraction and render-layer data transfer objects.

ui/ and engine/ only talk to :class:`SceneView` and these dataclasses.  A future backend
(Panda3D, VTK, ...) can implement the same interface without touching HUD or engine code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple

Vec3f = Tuple[float, float, float]
Quat = Tuple[float, float, float, float]


@dataclass(frozen=True)
class ScenePart:
    index: int
    def_id: str
    shape: str  # capsule | cylinder | engine | box | connector
    center_local: Vec3f
    size_local: Vec3f  # (diameter X, axial height Y, diameter Z)
    primary: str
    accent: str
    secondary: str
    metallic: float = 0.2
    roughness: float = 0.45
    label_zh: str = ""
    pickable: bool = True


@dataclass
class SceneDescription:
    parts: List[ScenePart]
    pick_parts: List[Any]  # render.picking.PickPart
    nozzle_y: float
    max_engine_thrust_n: float
    environment: dict = field(default_factory=dict)


@dataclass
class RenderFrame:
    rocket_pos: Vec3f
    rocket_quat: Quat
    flame_level: float = 0.0
    engine_on: bool = False
    highlighted_def: str = ""
    selected_def: str = ""
    throttle: float = 0.0


class SceneView(ABC):
    """Abstract 3D viewport consumed by the UI layer."""

    @abstractmethod
    def load_scene(self, scene: SceneDescription) -> None: ...

    @abstractmethod
    def apply_frame(self, frame: RenderFrame) -> None: ...

    @abstractmethod
    def tick(self, dt: float) -> None: ...

    @abstractmethod
    def focus_rocket(self) -> None: ...

    @abstractmethod
    def reset_view(self) -> None: ...

    @abstractmethod
    def toggle_follow(self) -> bool: ...

    @abstractmethod
    def show(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def grab(self, path: str | Path) -> bool: ...

    def set_part_callbacks(
        self,
        on_click: Optional[Callable[[str], None]] = None,
        on_hover: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_click = on_click
        self._on_hover = on_hover

    def set_selection(self, selected_def: str, highlighted_def: str = "") -> None:
        """Update selection/highlight visuals without waiting for an engine frame."""
        self._selected_def = selected_def
        self._highlighted_def = highlighted_def
        if getattr(self, "_scene", None) is not None and getattr(self, "_frame", None) is not None:
            self.apply_frame(self._frame)