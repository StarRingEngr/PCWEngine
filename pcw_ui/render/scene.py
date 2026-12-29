"""Backend-agnostic 3D scene description and per-frame render state (pure Python, no Qt).

Identity everywhere is the craft part ``uid``.  A :class:`SceneView` implementation only
ever receives :class:`SceneDescription` / :class:`RenderFrame` objects, so the Qt Quick 3D
backend can be replaced without touching the controller or the model layer.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

Vec3f = Tuple[float, float, float]
Quatf = Tuple[float, float, float, float]


@dataclass(frozen=True)
class ScenePart:
    uid: int
    def_id: str
    role: str
    asset_url: str = ""  # file:// URL of the GLB mesh; empty when not renderable
    position: Vec3f = (0.0, 0.0, 0.0)  # rocket-local metres (Y up, relative to COM)
    rotation: Quatf = (1.0, 0.0, 0.0, 0.0)
    size: Vec3f = (1.0, 1.0, 1.0)  # rocket-local extents (X, Y axial, Z)
    color: str = "#7B8BA0"
    pick_shape: str = "cylinder"  # cylinder | box | sphere
    decorative: bool = False
    exit_radius_m: float = 0.0  # engine nozzle exit radius (metres)
    engine: bool = False  # layered engine visuals: fixed mount + gimbal group
    pivot_from_top_frac: float = 0.5  # gimbal pivot position inside the engine part (core pivot = centre)


@dataclass
class SceneDescription:
    parts: List[ScenePart]  # renderable parts, ascending uid
    adapters: List[ScenePart]  # visual transition rings (decorative, uid = -1)
    bounds_min: Vec3f
    bounds_max: Vec3f
    height: float
    center_y: float
    radius: float
    nozzle_y: float  # rocket-local lowest rendered y (nozzle exit plane)
    contact_radius: float
    initial_position: Vec3f  # world render position of the rocket at t=0
    initial_rotation: Quatf
    pad_top_y: float  # world y of the pad deck top
    ground_y: float  # world y of the terrain
    tower_position: Vec3f = (0.0, 0.0, 0.0)
    tower_yaw_rad: float = 0.0
    stage_count: int = 0
    part_count_total: int = 0
    name: str = ""

    @property
    def rendered_uid_list(self) -> List[int]:
        return [p.uid for p in self.parts]

    def part_by_uid(self, uid: int) -> Optional[ScenePart]:
        for p in self.parts:
            if p.uid == uid:
                return p
        return None


@dataclass
class RenderFrame:
    """Per-frame state pushed from the controller into the scene view.

    ``rocket_pos`` is the rocket's render-frame position (in *locked* flight mode this is
    the constant craft anchor, the rocket never moves in render space).  ``craft_pos`` is
    the physical render-frame position of the craft at this instant; the environment is
    shifted by ``world_offset`` (= anchor - craft_pos) so every non-craft node follows the
    vehicle through the world while the vehicle itself stays pinned.
    """

    rocket_pos: Vec3f = (0.0, 0.0, 0.0)
    rocket_quat: Quatf = (1.0, 0.0, 0.0, 0.0)
    craft_pos: Vec3f = (0.0, 0.0, 0.0)
    world_offset: Vec3f = (0.0, 0.0, 0.0)
    selected_uid: int = -1
    hovered_uid: int = -1
    flame_level: float = 0.0
    engine_on: bool = False
    throttle: float = 0.0
    # rocket-local y of the nozzle relative to COM (from SceneDescription) — stored so the
    # view can keep a single source of truth for effect anchoring.
    nozzle_y: float = -1.0
    # v3: per-engine gimbal node states (pivot, quaternion, gimbal angles) in rocket-local coords
    engines: List[Dict[str, Any]] = field(default_factory=list)
    # v3: layered plume payloads (per engine: pos, rot, shapes, light) in rocket-local coords
    plumes: List[Dict[str, Any]] = field(default_factory=list)
    # v2: deployed parachute canopy shapes in rocket-local coords
    canopy: List[Dict[str, Any]] = field(default_factory=list)
    # v2: ground smoke intensity 0..1 (gated by plume model smoke)
    smoke: float = 0.0
    # v3: 3D attitude gizmo projection (also pushed directly through the render bridge)
    gizmo: Optional[Dict[str, Any]] = None


class SceneView(ABC):
    """Interface every 3D backend must implement (Qt Quick 3D is one of them)."""

    @abstractmethod
    def load_scene(self, scene: SceneDescription) -> None: ...

    @abstractmethod
    def apply_frame(self, frame: RenderFrame) -> None: ...

    @abstractmethod
    def tick(self, dt: float) -> None:
        """Advance camera smoothing / push view properties to the backend."""

    @abstractmethod
    def orbit(self, delta_yaw_deg: float, delta_pitch_deg: float) -> None: ...

    @abstractmethod
    def pan(self, dx_px: float, dy_px: float) -> None: ...

    @abstractmethod
    def zoom(self, steps: float, cursor_x: Optional[float] = None, cursor_y: Optional[float] = None) -> None: ...

    @abstractmethod
    def focus_part(self, uid: int) -> Optional[int]: ...

    @abstractmethod
    def reset_view(self, snap: bool = False) -> None: ...

    @abstractmethod
    def toggle_follow(self) -> bool: ...

    @abstractmethod
    def set_follow(self, follow: bool) -> None: ...

    @abstractmethod
    def set_shake_enabled(self, enabled: bool) -> None: ...

    def set_mode(self, mode: str) -> None:
        """Switch presentation environment (``"flight"`` launch site / ``"design"`` studio)."""
        return None

    def set_rings_json(self, payload_json: str) -> None:
        """Push the projected 3D attitude gizmo payload for the HUD overlay canvas."""
        return None

    @abstractmethod
    def pick(self, x: float, y: float) -> Optional[int]:
        """Return the uid under logical pixel (x, y), or None."""
        ...

    @abstractmethod
    def project_point(self, world_xyz: Vec3f) -> Optional[Tuple[float, float]]: ...

    @abstractmethod
    def resize(self, width: int, height: int) -> None: ...

    @abstractmethod
    def set_margins(self, left: float, right: float, top: float, bottom: float) -> None: ...

    @abstractmethod
    def camera_info(self) -> Dict[str, Any]: ...

    @abstractmethod
    def show(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    def grab(self) -> Any:  # pragma: no cover - backend specific
        raise NotImplementedError