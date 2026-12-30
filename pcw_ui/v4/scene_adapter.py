"""v4 render adapter: core geometry -> Qt Quick 3D payloads (low-poly meshes, no axis swap).

All dimensions/positions come from the core's ``analysis.parts[]``; this module only builds
presentation primitives.  The render frame is craft-local with origin at the instantaneous
COM (see :mod:`pcw_ui.render.frames`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..render import frames as fr
from ..render import qt_scene as qts
from ..render.scene import SceneDescription, ScenePart
from . import geometry as v4geo
from .mesh import get_bell_mesh, get_frustum_mesh, get_mesh_library


@dataclass(frozen=True)
class V4ScenePart(ScenePart):
    v4_shapes: Tuple[Dict[str, Any], ...] = ()
    v4_gimbal_shapes: Tuple[Dict[str, Any], ...] = ()
    v4_pivot_y: float = 0.0
    v4_is_engine: bool = False


def _mix_light(color: str, k: float = 0.32) -> str:
    try:
        c = color.lstrip("#")
        if len(c) != 6:
            return color
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        r = int(r + (255 - r) * k)
        g = int(g + (255 - g) * k)
        b = int(b + (255 - b) * k)
        return f"#{r:02X}{g:02X}{b:02X}"
    except Exception:
        return color


def _shape_mesh(url: str, color: str, *, highlight: bool = False, double_sided: bool = False, unlit: bool = False) -> Dict[str, Any]:
    c = _mix_light(color) if highlight else color
    sh: Dict[str, Any] = {
        "k": "mesh", "url": url, "p": [0.0, 0.0, 0.0], "r": [0.0, 0.0, 0.0],
        "s": [1.0, 1.0, 1.0], "c": c, "ch": _mix_light(color), "c0": color, "m": 0.25, "ro": 0.52,
    }
    if double_sided:
        sh["nc"] = 1
    if unlit:
        sh["u"] = 1
        sh["ns"] = 1
    return sh


def _shape_cyl(pos: Sequence[float], diameter: float, height: float, color: str, *, highlight: bool = False, e: float = 0.0, opacity: Optional[float] = None, unlit: bool = False) -> Dict[str, Any]:
    c = _mix_light(color) if highlight else color
    sh: Dict[str, Any] = {
        "k": "cyl", "p": [float(pos[0]), float(pos[1]), float(pos[2])], "r": [0.0, 0.0, 0.0],
        "s": [float(diameter), float(height), float(diameter)], "c": c, "ch": _mix_light(color), "c0": color, "m": 0.3, "ro": 0.48,
    }
    if e > 0:
        sh["e"] = float(e)
    if opacity is not None:
        sh["a"] = float(opacity)
    if unlit:
        sh["u"] = 1
        sh["ns"] = 1
    return sh


def _shape_box(pos: Sequence[float], size: Sequence[float], color: str, *, highlight: bool = False, euler: Sequence[float] = (0.0, 0.0, 0.0), opacity: Optional[float] = None, unlit: bool = False) -> Dict[str, Any]:
    c = _mix_light(color) if highlight else color
    sh: Dict[str, Any] = {
        "k": "box", "p": [float(pos[0]), float(pos[1]), float(pos[2])],
        "r": [float(euler[0]), float(euler[1]), float(euler[2])],
        "s": [float(size[0]), float(size[1]), float(size[2])], "c": c, "ch": _mix_light(color), "c0": color, "m": 0.2, "ro": 0.55,
    }
    if opacity is not None:
        sh["a"] = float(opacity)
    if unlit:
        sh["u"] = 1
        sh["ns"] = 1
    return sh


def _shape_sphere(pos: Sequence[float], diameter: float, color: str, *, opacity: Optional[float] = None, unlit: bool = False, e: float = 0.0) -> Dict[str, Any]:
    sh: Dict[str, Any] = {
        "k": "sphere", "p": [float(pos[0]), float(pos[1]), float(pos[2])], "r": [0.0, 0.0, 0.0],
        "s": [float(diameter), float(diameter), float(diameter)], "c": color, "ch": _mix_light(color), "c0": color, "m": 0.0, "ro": 0.8,
    }
    if opacity is not None:
        sh["a"] = float(opacity)
    if unlit:
        sh["u"] = 1
        sh["ns"] = 1
    if e > 0:
        sh["e"] = float(e)
    return sh


def _part_engine_geometry(p: Dict[str, Any]) -> Dict[str, Any]:
    eg = p.get("engine_geometry")
    if isinstance(eg, dict) and eg:
        return eg
    h = float(p.get("height_m", 1.2))
    base = 0.42
    re = float(p.get("r_bottom_m", 0.34))
    rt = 0.12
    return {
        "base_height_m": base,
        "pivot_offset_m": base,
        "nozzle_length_m": max(0.1, h - base),
        "nozzle_exit_radius_m": re,
        "nozzle_throat_radius_m": rt,
        "base_radius_m": float(p.get("r_top_m", 0.46)),
        "height_m": h,
        "pivot_local_m": [0.0, h * 0.5 - base, 0.0],
        "exit_local_m": [0.0, -h * 0.5, 0.0],
    }


def build_part_render(p: Dict[str, Any], com_local: Sequence[float], *, selected: bool = False, hovered: bool = False) -> V4ScenePart:
    uid = int(p.get("uid", 0))
    def_id = str(p.get("def") or p.get("id") or "")
    kind = str(p.get("kind") or p.get("role") or "")
    color = str(p.get("color") or "#8B98A8")
    # v7: optional per-part render quaternion (relative orientation for free assemblies)
    _rq = p.get("_render_quat")
    rot = (1.0, 0.0, 0.0, 0.0)
    if isinstance(_rq, (list, tuple)) and len(_rq) >= 4:
        try:
            rw, rx, ry, rz = (float(_rq[0]), float(_rq[1]), float(_rq[2]), float(_rq[3]))
            rn = math.sqrt(rw * rw + rx * rx + ry * ry + rz * rz)
            if rn > 1e-9:
                rot = (rw / rn, rx / rn, ry / rn, rz / rn)
        except (TypeError, ValueError):
            pass
    rb = float(p.get("r_bottom_m", 1.0))
    rt = float(p.get("r_top_m", rb))
    h = float(p.get("height_m", 1.0))
    pos_local = fr.vec_as_tuple(p.get("position_local_m"))
    rel = fr.part_render_position(pos_local, com_local)
    highlight = bool(selected or hovered)
    radius = max(rb, rt, 0.05)
    if kind == "engine":
        eg = _part_engine_geometry(p)
        base_h = float(eg.get("base_height_m", 0.42))
        L = float(eg.get("nozzle_length_m", max(0.1, h - base_h)))
        re = float(eg.get("nozzle_exit_radius_m", rb))
        rth = float(eg.get("nozzle_throat_radius_m", 0.12))
        base_r = float(eg.get("base_radius_m", rt))
        top_y = h * 0.5
        pivot_y = float((eg.get("pivot_local_m") or [0.0, top_y - base_h, 0.0])[1])
        fixed: List[Dict[str, Any]] = [
            _shape_cyl((0.0, top_y - 0.055, 0.0), 2.0 * base_r * 1.04, 0.11, "#4F5A66", highlight=highlight),
            _shape_box((0.0, top_y - base_h * 0.40, 0.0), (base_r * 1.55, max(0.08, base_h * 0.46), base_r * 0.46), "#5E584F", highlight=highlight),
            _shape_box((0.0, top_y - base_h * 0.40, 0.0), (base_r * 0.46, max(0.08, base_h * 0.46), base_r * 1.55), "#5E584F", highlight=highlight),
            _shape_cyl((0.0, top_y - base_h * 0.68, 0.0), base_r * 1.35, max(0.08, base_h * 0.44), "#8C7559", highlight=highlight),
            _shape_cyl((0.0, pivot_y, 0.0), base_r * 0.72, max(0.06, base_h * 0.20), "#3B424A", highlight=highlight),
        ]
        # gimbal envelope: short collar + low-poly bell cone from pivot down to exit.
        # Dimensions are taken verbatim from core engine_geometry (pivot_local_m / exit_local_m /
        # nozzle_exit_radius_m / nozzle_throat_radius_m); Qt built-in primitives only (no GLB).
        prop = p.get("properties") or {}
        pivot_local = eg.get("pivot_local_m") or [0.0, pivot_y, 0.0]
        exit_local = eg.get("exit_local_m") or [0.0, -h * 0.5, 0.0]
        ex_y = float(exit_local[1])
        pv_y = float(pivot_local[1])
        gimbal: List[Dict[str, Any]] = []
        # One continuous revolution mesh (64 slices): chamber rings -> throat -> smooth bell
        # to the core exit plane/radius.  No stacked rings / lip bands / built-in cone.
        bell_gid, _bell_mesh, bell_stats = get_bell_mesh(0.0, ex_y - pv_y, rth, re, r_chamber=max(rth * 1.65, rth * 1.2), slices=64)
        bell_shape: Dict[str, Any] = {
            "k": "mesh",
            "gid": bell_gid,
            "url": "",
            "p": [0.0, 0.0, 0.0],
            "r": [0.0, 0.0, 0.0],
            "s": [1.0, 1.0, 1.0],
            "c": _mix_light("#9A7A55") if highlight else "#9A7A55",
            "ch": _mix_light("#9A7A55"),
            "c0": "#9A7A55",
            "m": 0.35, "ro": 0.46, "nc": 1,
            "mesh": bell_stats,
        }
        gimbal.append(bell_shape)
        shapes = tuple(fixed)
        gshapes = tuple(gimbal)
        pivot_from_top_frac = (top_y - pivot_y) / max(1e-6, h)
        return V4ScenePart(
            uid=uid, def_id=def_id, role=kind, position=rel, rotation=rot,
            size=(2.0 * radius, h, 2.0 * radius), color=color, pick_shape="cylinder",
            decorative=False, exit_radius_m=re, engine=True, pivot_from_top_frac=pivot_from_top_frac,
            v4_shapes=shapes, v4_gimbal_shapes=gshapes, v4_pivot_y=pivot_y, v4_is_engine=True,
        )
    shapes = _frustum_shapes(rb, rt, h, color, highlight=highlight)
    return V4ScenePart(
        uid=uid, def_id=def_id, role=kind, position=rel, rotation=rot,
        size=(2.0 * radius, h, 2.0 * radius), color=color, pick_shape="cylinder",
        decorative=False, exit_radius_m=0.0, engine=False, pivot_from_top_frac=0.5,
        v4_shapes=shapes, v4_gimbal_shapes=(), v4_pivot_y=0.0, v4_is_engine=False,
    )


def build_v4_scene(
    parts: Sequence[Dict[str, Any]],
    com_local: Sequence[float],
    *,
    selected_uid: int = -1,
    hovered_uid: int = -1,
    mode: str = "design",
    pad_top_y: float = 5.0,
    ground_y: float = 0.0,
    initial_quat: Sequence[float] = (1.0, 0.0, 0.0, 0.0),
) -> SceneDescription:
    out: List[V4ScenePart] = []
    min_y, max_y, max_r = 0.0, 0.0, 0.5
    for p in sorted(parts, key=lambda q: int(q.get("uid", 0))):
        uid = int(p.get("uid", 0))
        rp = build_part_render(p, com_local, selected=(uid == selected_uid), hovered=(uid == hovered_uid and uid != selected_uid))
        out.append(rp)
        y = float(rp.position[1])
        h = float(rp.size[1])
        min_y = min(min_y, y - h * 0.5)
        max_y = max(max_y, y + h * 0.5)
        max_r = max(max_r, float(rp.size[0]) * 0.5)
    span = max(0.5, max_y - min_y)
    bound_r = max(max_r * 1.15, 0.8)
    center_y = 0.5 * (min_y + max_y)
    # symmetric x/z bounds keep the design orbit target at (0, center_y, 0)
    scene = SceneDescription(
        parts=out,
        adapters=[],
        bounds_min=(-bound_r, min_y, -bound_r),
        bounds_max=(bound_r, max_y, bound_r),
        height=span,
        center_y=center_y,
        radius=span * 0.5 * 1.05,
        nozzle_y=min_y,
        contact_radius=bound_r,
        initial_position=(0.0, 0.0, 0.0),
        initial_rotation=tuple(float(v) for v in initial_quat),
        pad_top_y=float(pad_top_y),
        ground_y=float(ground_y),
        tower_position=(0.0, 0.0, 0.0),
        tower_yaw_rad=0.0,
        stage_count=1,
        part_count_total=len(out),
        name="v4",
    )
    return scene


def _frustum_shapes(r_bottom: float, r_top: float, height: float, color: str, *, highlight: bool = False, slices: int = 64) -> Tuple[Dict[str, Any], ...]:
    """Single continuous revolution mesh for every controller/tank frustum (U3).

    Equal radii, a non-equal frustum and a cone end (r_top->0) all use the same
    pipeline: one mesh, 64 circumferential slices, shared ring vertices, analytic
    normals and independent end caps.  No stacked / overlapping cylinder layers.
    Selection is a material tint only (no overlay shell).
    """
    rb = max(0.0, float(r_bottom))
    rt = max(0.0, float(r_top))
    h = max(1e-4, float(height))
    c = _mix_light(color) if highlight else color
    gid, _mesh, stats = get_frustum_mesh(rb, rt, h, slices=max(48, int(slices)))
    return ({
        "k": "mesh",
        "gid": gid,
        "url": "",
        "p": [0.0, 0.0, 0.0],
        "r": [0.0, 0.0, 0.0],
        "s": [1.0, 1.0, 1.0],
        "c": c,
        "ch": _mix_light(color),
        "c0": color,
        "m": 0.28,
        "ro": 0.50,
        "nc": 1,
        "mesh": stats,
    },)


def _shape_cone(pos: Sequence[float], diameter: float, height: float, color: str, *, highlight: bool = False, flip: bool = False) -> Dict[str, Any]:
    c = _mix_light(color) if highlight else color
    sh: Dict[str, Any] = {
        "k": "cone", "p": [float(pos[0]), float(pos[1]), float(pos[2])],
        "r": [180.0, 0.0, 0.0] if flip else [0.0, 0.0, 0.0],
        "s": [float(diameter), float(height), float(diameter)], "c": c, "ch": _mix_light(color), "c0": color, "m": 0.28, "ro": 0.5,
    }
    return sh


def build_node_marker_shape(pos_rocket_local: Sequence[float], radius_m: float, *, highlighted: bool = False) -> Dict[str, Any]:
    color = "#FFB547" if highlighted else "#38B6FF"
    d = max(0.16, min(0.6, radius_m * 0.24 if radius_m > 0 else 0.22))
    return {
        "k": "sphere", "p": [float(pos_rocket_local[0]), float(pos_rocket_local[1]), float(pos_rocket_local[2])],
        "r": [0.0, 0.0, 0.0], "s": [d, d, d], "c": color, "c0": color,
        "a": 0.92, "u": 1, "ns": 1, "nc": 1,
    }


def build_handle_shape(pos: Sequence[float], kind: str, *, active: bool = False) -> Dict[str, Any]:
    color = "#FFD166" if active else ("#FF9A3D" if kind in ("top", "bottom") else "#7CFFF2")
    s = 0.16
    return {
        "k": "sphere", "p": [float(pos[0]), float(pos[1]), float(pos[2])],
        "r": [0.0, 0.0, 0.0], "s": [s, s, s], "c": color, "c0": color,
        "a": 0.96, "u": 1, "ns": 1, "nc": 1,
    }


class V4SceneView(qts.QtSceneView):
    """QtSceneView with v4 payload builder + optional shared single-window QQuickView."""

    def __init__(self, backend: Any, *, app: str, external_view: Any = None, width: int = 1400, height: int = 860, layout: Any = None) -> None:
        super().__init__(
            backend,
            app=app,
            width=width,
            height=height,
            layout=layout,
            external_view=external_view,
            load_root=False,
            set_context=False,
        )
        try:
            # Hold the rootContext wrapper: a temporary PySide6 wrapper may be GC'd
            # before QML resolves `meshLab`, leaving it undefined/null.
            self._root_ctx = self.view.rootContext()
            self._root_ctx.setContextProperty("meshLab", get_mesh_library())
        except Exception:
            self._root_ctx = None

    def _parts_payload(self, scene: SceneDescription, definitions: Optional[dict] = None) -> str:
        import json

        items: List[Dict[str, Any]] = []
        sel_uid, hov_uid = self._highlight
        for p in scene.parts:
            if not isinstance(p, V4ScenePart):
                continue
            mark = int(p.uid) == sel_uid or int(p.uid) == hov_uid
            items.append({
                "uid": int(p.uid),
                "authored": False,
                "url": "",
                "def": p.def_id,
                "role": p.role,
                "px": round(float(p.position[0]), 5),
                "py": round(float(p.position[1]), 5),
                "pz": round(float(p.position[2]), 5),
                "qw": 1.0, "qx": 0.0, "qy": 0.0, "qz": 0.0,
                "sx": round(float(p.size[0]), 4),
                "sy": round(float(p.size[1]), 4),
                "sz": round(float(p.size[2]), 4),
                "color": p.color,
                "engine": bool(p.v4_is_engine),
                "pivotY": round(float(p.v4_pivot_y), 5),
                "exitRadius": round(float(p.exit_radius_m), 4),
                "highlighted": bool(mark),
                "shapes": list(p.v4_shapes),
                "gimbal": list(p.v4_gimbal_shapes),
            })
        return json.dumps(items, ensure_ascii=False, separators=(",", ":"))

    def load_v4_scene(
        self,
        parts: Sequence[Dict[str, Any]],
        com_local: Sequence[float],
        *,
        mode: str,
        selected_uid: int = -1,
        hovered_uid: int = -1,
        preserve_camera: bool = False,
        pad_top_y: float = 5.0,
        ground_y: float = 0.0,
        initial_quat: Sequence[float] = (1.0, 0.0, 0.0, 0.0),
    ) -> SceneDescription:
        scene = build_v4_scene(
            parts, com_local, selected_uid=selected_uid, hovered_uid=hovered_uid,
            mode=mode, pad_top_y=pad_top_y, ground_y=ground_y, initial_quat=initial_quat,
        )
        self._highlight = (int(selected_uid), int(hovered_uid) if int(hovered_uid) != int(selected_uid) else -1)
        self.bridge.set_selection(int(selected_uid), int(hovered_uid))
        self.load_scene(scene, mode=mode, anchor=(0.0, 0.0, 0.0), preserve_camera=preserve_camera)
        return scene

    def refresh_v4_parts(
        self,
        parts: Sequence[Dict[str, Any]],
        com_local: Sequence[float],
        *,
        selected_uid: int = -1,
        hovered_uid: int = -1,
        pad_top_y: float = 5.0,
        ground_y: float = 0.0,
    ) -> None:
        """Rebuild part nodes at new COM-relative positions without touching the camera."""
        scene = build_v4_scene(
            parts, com_local, selected_uid=selected_uid, hovered_uid=hovered_uid,
            pad_top_y=pad_top_y, ground_y=ground_y,
        )
        self.scene = scene
        self._highlight = (int(selected_uid), int(hovered_uid) if int(hovered_uid) != int(selected_uid) else -1)
        self.bridge.set_selection(int(selected_uid), int(hovered_uid))
        self.bridge.set_parts(self._parts_payload(scene))

    def set_highlight_live(self, selected_uid: int, hovered_uid: int) -> None:
        """Hover/selection emphasis without rebuilding the scene or bumping sceneVersion.

        ShapeNode.material reads bridge.selectedUid/hoveredUid live, so pointer hover only
        emits selectionChanged instead of rebuilding every part payload on the next tick.
        """
        sel, hov = int(selected_uid), int(hovered_uid)
        self._highlight = (sel, hov if hov != sel else -1)
        self.bridge.set_selection(sel, hov)
        self._apply_sel_labels()

    def set_v4_rocket_pose(self, quat: Sequence[float], world_offset: Sequence[float]) -> None:
        q = (float(quat[0]), float(quat[1]), float(quat[2]), float(quat[3]))
        self._rocket_pos = (0.0, 0.0, 0.0)
        self._rocket_quat = q
        self.bridge.set_rocket((0.0, 0.0, 0.0), q)
        self.bridge.set_world_offset(tuple(float(v) for v in world_offset))

    def push_engines(self, engines: Sequence[Dict[str, Any]]) -> None:
        import json

        self.bridge.set_engines(json.dumps(list(engines), ensure_ascii=False, separators=(",", ":")))

    def push_plumes(self, plumes: Sequence[Dict[str, Any]]) -> None:
        import json

        self.bridge.set_plumes(json.dumps(list(plumes), ensure_ascii=False, separators=(",", ":")))

    def set_smoke(self, level: float) -> None:
        self.bridge.set_smoke(float(level))

    def set_canopy(self, items: Sequence[Dict[str, Any]]) -> None:
        import json

        self.bridge.set_canopy(json.dumps(list(items), ensure_ascii=False, separators=(",", ":")))