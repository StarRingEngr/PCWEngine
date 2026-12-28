"""Build a backend-agnostic :class:`SceneDescription` from a :class:`CraftDocument`."""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from ..assets import factory
from ..model import visual
from ..model.package import CraftDocument
from . import coordinates as co
from .scene import SceneDescription, ScenePart

PAD_THICKNESS = 1.4
TOWER_OFFSET_XZ: Tuple[float, float] = (-4.35, 2.9)


def _rotated_aabb(center, quat, ext) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    hx, hy, hz = ext[0] * 0.5, ext[1] * 0.5, ext[2] * 0.5
    mn = [1e9, 1e9, 1e9]
    mx = [-1e9, -1e9, -1e9]
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            for sz in (-1.0, 1.0):
                p = co.quat_rotate_vec(quat, (sx * hx, sy * hy, sz * hz))
                for k in range(3):
                    v = center[k] + p[k]
                    mn[k] = min(mn[k], v)
                    mx[k] = max(mx[k], v)
    return (mn[0], mn[1], mn[2]), (mx[0], mx[1], mx[2])


def build_scene_description(
    document: CraftDocument,
    initial_position: Tuple[float, float, float],
    initial_rotation: Tuple[float, float, float, float],
) -> SceneDescription:
    factory.ensure_assets()
    parts: List[ScenePart] = []
    for part in document.rendered_parts:
        center = co.craft_part_center_local((part.pos.x, part.pos.y, part.pos.z), (document.com.x, document.com.y, document.com.z))
        quat = co.craft_part_quat_local(part.rot)
        ext = co.craft_part_extents_local(part.size)
        key = visual.asset_key_for(part.def_id, part.role, part.category, renderable=part.render)
        accent = visual.role_color(part.role)
        path = factory.part_asset_path(key, part.size.x, part.size.y, part.size.z, accent) if key else None
        url = factory.file_url(path) if path is not None else ""
        shape = "box" if (key in ("generic_structure", "generic_box") or part.role == "structure") else "cylinder"
        parts.append(
            ScenePart(
                uid=part.uid,
                def_id=part.def_id,
                role=part.role,
                asset_url=url,
                position=(center[0], center[1], center[2]),
                rotation=quat,
                size=(ext[0], ext[1], ext[2]),
                color=accent,
                pick_shape=shape,
            )
        )
    parts.sort(key=lambda p: p.uid)

    # bounds across rendered parts
    mn = [1e9, 1e9, 1e9]
    mx = [-1e9, -1e9, -1e9]
    for p in parts:
        a, b = _rotated_aabb(p.position, p.rotation, p.size)
        for k in range(3):
            mn[k] = min(mn[k], a[k])
            mx[k] = max(mx[k], b[k])
    if not parts:
        mn = [-0.5, -0.5, -0.5]
        mx = [0.5, 0.5, 0.5]

    # visual adapter rings between stacked neighbours with a visible gap
    adapters: List[ScenePart] = []
    by_height = sorted(parts, key=lambda p: p.position[1])
    for low, high in zip(by_height, by_height[1:]):
        gap = (high.position[1] - high.size[1] * 0.5) - (low.position[1] + low.size[1] * 0.5)
        r_low = min(low.size[0], low.size[2]) * 0.5
        r_high = min(high.size[0], high.size[2]) * 0.5
        if gap > 0.02 and min(r_low, r_high) > 0.12:
            r = min(r_low, r_high) * 0.86
            h = gap + 0.14
            y = (low.position[1] + low.size[1] * 0.5 + high.position[1] - high.size[1] * 0.5) * 0.5
            path = factory.adapter_asset_path(2.0 * r, 2.0 * r, h)
            if path is not None:
                adapters.append(
                    ScenePart(
                        uid=-1,
                        def_id="adapter_ring",
                        role="structure",
                        asset_url=factory.file_url(path),
                        position=(0.0, y, 0.0),
                        rotation=co.IDENTITY_QUAT,
                        size=(2.0 * r, h, 2.0 * r),
                        color="#9FB3CC",
                        decorative=True,
                    )
                )

    nozzle_y = min(p.position[1] - p.size[1] * 0.5 for p in parts) if parts else -1.0
    height = max(0.5, mx[1] - mn[1])
    center_y = 0.5 * (mx[1] + mn[1])
    radius = max(0.25, max(max(p.size[0], p.size[2]) for p in parts) * 0.5) if parts else 0.5

    init = (float(initial_position[0]), float(initial_position[1]), float(initial_position[2]))
    pad_top_y = init[1] + nozzle_y
    ground_y = pad_top_y - PAD_THICKNESS
    tx, tz = TOWER_OFFSET_XZ
    tower_yaw = math.atan2(tz, -tx)
    return SceneDescription(
        parts=parts,
        adapters=adapters,
        bounds_min=(mn[0], mn[1], mn[2]),
        bounds_max=(mx[0], mx[1], mx[2]),
        height=height,
        center_y=center_y,
        radius=radius,
        nozzle_y=nozzle_y,
        contact_radius=float(document.contact_radius),
        initial_position=init,
        initial_rotation=co.quat_normalize(initial_rotation),
        pad_top_y=pad_top_y,
        ground_y=ground_y,
        tower_position=(tx, ground_y, tz),
        tower_yaw_rad=tower_yaw,
        stage_count=len(document.stages),
        part_count_total=len(document.parts),
        name=document.label,
    )