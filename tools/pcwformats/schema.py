"""``pcw.craft/1`` package schema: validation, read/write helpers and offline summaries.

This module is format-native: it deliberately knows nothing about JNO XML or any external
format. External adapters (``pcwformats.jno``) produce packages that must satisfy this schema.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

PCW_CRAFT_FORMAT = "pcw.craft/1"

VALID_CATEGORIES = {"command", "fuel", "engine", "structure", "power", "procedural"}
VALID_ROLES = {"command", "controller", "tank", "engine", "parachute", "crew", "structure", "unknown"}
VALID_SOURCE_KINDS = {"native", "jno-xml", "scenario"}

# Offline fallback mirror of the native PartDefs (v2 physically consistent nominal parameters).
# The authoritative source of PartDef facts is the Rust core (Query::PartCatalog); this mirror
# exists only so `pcwformats inspect` can print a mass/thrust summary without spawning the engine.
# Keep in sync with crates/pcw-core/src/builder.rs (covered by tests).
OFFLINE_REFERENCE_DEFS: dict[str, dict[str, Any]] = {
    "capsule_mk2": {
        "dry_mass": 950.0,
        "size": [2.0, 2.0, 2.9],
        "category": "command",
        "role": "command",
        "resources": {"power": {"capacity": 3.6e6, "density": 0.0}},
        "engine": None,
    },
    "fuel_tank_medium": {
        "dry_mass": 420.0,
        "size": [2.0, 2.0, 3.5],
        "category": "fuel",
        "role": "tank",
        "resources": {"kerolox": {"capacity": 6400.0, "density": 1.0}},
        "engine": None,
    },
    "engine_chem_m2": {
        "dry_mass": 560.0,
        "size": [1.8, 1.8, 2.9],
        "category": "engine",
        "role": "engine",
        "resources": {},
        "engine": {
            "kind": "chemical",
            "thrust_vac": 130000.0,
            "isp_vac": 290.0,
            "propellant": "kerolox",
            "propellant_kind": "kerolox",
            "nozzle_area_ratio": 8.0,
            "chamber_pressure_pa": 4320826.0,
            "nozzle_exit_radius_m": 0.17,
            "design_altitude_m": 2800.0,
            "gamma": 1.2,
            "min_throttle": 0.4,
            "gimbal_max_deg": 8.0,
            "gimbal_max_rate_deg_s": 20.0,
            "throttle_response_time_s": 0.12,
            "gimbal_response_time_s": 0.08,
            "thrust_dir_body": {"x": 0.0, "y": 0.0, "z": -1.0},
        },
    },
    "parachute_canister": {
        "dry_mass": 65.0,
        "size": [0.7, 0.7, 0.35],
        "category": "structure",
        "role": "parachute",
        "resources": {},
        "engine": None,
        "parachute": {"canopy_area_m2": 60.0, "drag_coefficient": 1.4},
    },
    "crew_member": {
        "dry_mass": 80.0,
        "size": [0.4, 0.4, 0.9],
        "category": "command",
        "role": "crew",
        "resources": {},
        "engine": None,
    },
    # Passive unsupported-part placeholder (matches pcw-core builtin "truss").
    "truss": {
        "dry_mass": 40.0,
        "size": [1.5, 1.5, 1.0],
        "category": "structure",
        "role": "unknown",
        "resources": {},
        "engine": None,
    },
}
OFFLINE_REFERENCE_DEFS["crew_member"]["render"] = False


def attachment_nodes_for(def_id: str, size: list[float], role: str = "") -> list[dict[str, Any]]:
    """Mirror of pcw-core PartDef::default_attachment_nodes (v3 attachment-node contract)."""
    radius = max(min(float(size[0]), float(size[1])) * 0.5, 0.02)
    if def_id == "crew_member" or role == "crew":
        return [{
            "id": "mount",
            "position_m": [0.0, 0.0, 0.0],
            "normal": [0.0, 0.0, 1.0],
            "radius_m": radius,
            "interface_type": "interior",
            "accepts": ["interior"],
        }]
    hz = float(size[2]) * 0.5
    nodes = [
        {
            "id": "top",
            "position_m": [0.0, 0.0, -hz],
            "normal": [0.0, 0.0, -1.0],
            "radius_m": radius,
            "interface_type": "stack",
            "accepts": ["stack"],
        },
        {
            "id": "bottom",
            "position_m": [0.0, 0.0, hz],
            "normal": [0.0, 0.0, 1.0],
            "radius_m": radius,
            "interface_type": "stack",
            "accepts": ["stack"],
        },
    ]
    if def_id == "capsule_mk2":
        nodes.append({
            "id": "interior",
            "position_m": [0.0, 0.0, 0.0],
            "normal": [0.0, 0.0, -1.0],
            "radius_m": max(radius * 0.6, 0.05),
            "interface_type": "interior",
            "accepts": ["interior"],
        })
    return nodes


def infer_connection_nodes(
    parent_def: str,
    parent_size: list[float],
    parent_pos: list[float],
    child_def: str,
    child_size: list[float],
    child_pos: list[float],
) -> tuple[str, str, str]:
    """Infer (parent_node, child_node, connection_type) from defs and part positions."""
    pnodes = attachment_nodes_for(parent_def, parent_size)
    cnodes = attachment_nodes_for(child_def, child_size)
    best: tuple[float, str, str, str] | None = None
    for pn in pnodes:
        for cn in cnodes:
            if cn["interface_type"] not in pn["accepts"]:
                continue
            if sum(pn["normal"][i] * cn["normal"][i] for i in range(3)) >= -0.5:
                continue
            ideal = [parent_pos[i] + pn["position_m"][i] - cn["position_m"][i] for i in range(3)]
            residual = math.sqrt(sum((ideal[i] - child_pos[i]) ** 2 for i in range(3)))
            if residual <= 0.05 and (best is None or residual < best[0]):
                ctype = "interior" if (pn["interface_type"] == "interior" or cn["id"] == "mount") else "stack"
                best = (residual, pn["id"], cn["id"], ctype)
    if best is not None:
        return best[1], best[2], best[3]
    dz = float(child_pos[2]) - float(parent_pos[2])
    prefer_p, prefer_c = ("bottom", "top") if dz >= 0.0 else ("top", "bottom")
    for pn_id, cn_id in ((prefer_p, prefer_c), ("bottom", "top"), ("top", "bottom")):
        pn = next((n for n in pnodes if n["id"] == pn_id), None)
        cn = next((n for n in cnodes if n["id"] == cn_id), None)
        if pn and cn and cn["interface_type"] in pn["accepts"] and sum(pn["normal"][i] * cn["normal"][i] for i in range(3)) < -0.5:
            return pn_id, cn_id, "stack"
    # External JNO hierarchies are not guaranteed to respect native node compatibility
    # (e.g. a crew member parented under a stack node). Bridge them best-effort instead of
    # rejecting the whole craft; native packages always go through exact matching above.
    p_interior = next((n for n in pnodes if n["id"] == "interior"), None)
    c_mount = next((n for n in cnodes if n["id"] == "mount"), None)
    if p_interior is not None and c_mount is not None:
        return "interior", "mount", "interior"
    for pn_id, cn_id in ((prefer_p, prefer_c), ("bottom", "top"), ("top", "bottom")):
        pn = next((n for n in pnodes if n["id"] == pn_id), None)
        cn = next((n for n in cnodes if n["id"] == cn_id), None)
        if pn is not None and cn is not None:
            return pn_id, cn_id, "stack"
    return pnodes[0]["id"], cnodes[0]["id"], "stack"


for _def_id, _def in OFFLINE_REFERENCE_DEFS.items():
    _def["attachment_nodes"] = attachment_nodes_for(_def_id, _def["size"], _def.get("role", ""))

SEA_LEVEL_PRESSURE_PA = 101325.0
STANDARD_GRAVITY_M_S2 = 9.80665

# ---- v4 MVP parametric part defaults (offline mirror of crates/pcw-core/src/v4.rs + builder.rs) ----
V4_TANK_STEEL_DENSITY = 7850.0
V4_TANK_ALLOWABLE_PA = 120.0e6
V4_TANK_DESIGN_PRESSURE_PA = 0.30e6
V4_TANK_PROPELLANT_DENSITY = 1015.0
V4_TANK_MIN_WALL_M = 0.0025
V4_TANK_CAP_FACTOR = 1.5
V4_TANK_ATTACHMENT_FACTOR = 1.10
V4_CTRL_MIN_WALL_M = 0.0020
V4_CTRL_CAP_M = 0.0030
V4_CTRL_STIFFENER_FACTOR = 1.10
V4_CTRL_AVIONICS_KG = 45.0
V4_ENGINE_FIXED_BASE_KG = 280.0
V4_ENGINE_BELL_REF_KG = 180.0
V4_ENGINE_NOZZLE_REF_M = 0.78
V4_ENGINE_EXIT_REF_M = 0.55
V4_ENGINE_DEFAULTS = {
    "kind": "chemical",
    "thrust_vac": 200000.0,
    "isp_vac": 330.0,
    "propellant": "kerolox",
    "propellant_kind": "kerolox",
    "nozzle_area_ratio": (0.55 / 0.12) ** 2,
    "chamber_pressure_pa": 3.0e6,
    "nozzle_exit_radius_m": 0.55,
    "design_altitude_m": 3000.0,
    "gamma": 1.2,
    "min_throttle": 0.05,
    "gimbal_max_deg": 8.0,
    "gimbal_max_rate_deg_s": 18.0,
    "throttle_response_time_s": 0.10,
    "gimbal_response_time_s": 0.08,
    "thrust_dir_body": {"x": 0.0, "y": 0.0, "z": -1.0},
}


def _v4_frustum_volume(r_b: float, r_t: float, h: float) -> float:
    return math.pi * h / 3.0 * (r_b * r_b + r_b * r_t + r_t * r_t)


def _v4_frustum_slant(r_b: float, r_t: float, h: float) -> float:
    return math.sqrt(h * h + (r_b - r_t) ** 2)


def v4_tank_props(r_b: float, r_t: float, h: float) -> tuple[float, float]:
    """Return (dry_mass_kg, propellant_capacity_kg) for the steel kerolox tank."""
    rmax = max(r_b, r_t)
    wall = max(V4_TANK_MIN_WALL_M, V4_TANK_DESIGN_PRESSURE_PA * rmax / V4_TANK_ALLOWABLE_PA)
    side = math.pi * (r_b + r_t) * _v4_frustum_slant(r_b, r_t, h)
    ends = math.pi * (r_b * r_b + r_t * r_t)
    shell_vol = side * wall + ends * wall * V4_TANK_CAP_FACTOR
    dry = V4_TANK_STEEL_DENSITY * shell_vol * V4_TANK_ATTACHMENT_FACTOR
    rb_in = max(r_b - wall, 0.0)
    rt_in = max(r_t - wall, 0.0)
    h_in = max(h - 2.0 * wall * V4_TANK_CAP_FACTOR, 0.0)
    capacity = _v4_frustum_volume(rb_in, rt_in, h_in) * V4_TANK_PROPELLANT_DENSITY
    return dry, capacity


def v4_ctrl_dry_mass(r_b: float, r_t: float, h: float) -> float:
    side = math.pi * (r_b + r_t) * _v4_frustum_slant(r_b, r_t, h)
    ends = math.pi * (r_b * r_b + r_t * r_t)
    shell_vol = side * V4_CTRL_MIN_WALL_M + ends * V4_CTRL_CAP_M
    return V4_CTRL_AVIONICS_KG + V4_TANK_STEEL_DENSITY * shell_vol * V4_CTRL_STIFFENER_FACTOR


def v4_engine_divergence_eta(nozzle_length_m: float, exit_radius_m: float, area_ratio: float) -> float:
    if nozzle_length_m <= 0.0 or exit_radius_m <= 0.0 or area_ratio <= 1.0:
        return 1.0
    r_t = exit_radius_m / math.sqrt(area_ratio)
    alpha = math.atan(max(exit_radius_m - r_t, 0.0) / nozzle_length_m)
    return (1.0 + math.cos(alpha)) * 0.5


def v4_engine_nozzle_mass(nozzle_length_m: float, exit_radius_m: float) -> float:
    return (
        V4_ENGINE_BELL_REF_KG
        * (exit_radius_m / V4_ENGINE_EXIT_REF_M) ** 2
        * max(nozzle_length_m / V4_ENGINE_NOZZLE_REF_M, 0.05)
    )


def nozzle_exit_pressure_ratio(area_ratio: float, gamma: float) -> float:
    """Solve isentropic area-Mach relation for exit Mach and return p_e / p_c."""
    if area_ratio <= 1.0 or gamma <= 1.0001:
        return 1.0

    def area_mach(m: float) -> float:
        return (1.0 / m) * ((2.0 / (gamma + 1.0)) * (1.0 + 0.5 * (gamma - 1.0) * m * m)) ** (
            (gamma + 1.0) / (2.0 * (gamma - 1.0))
        )

    lo, hi = 1.0000001, 2.0
    while area_mach(hi) < area_ratio:
        hi *= 2.0
    for _ in range(120):
        mid = 0.5 * (lo + hi)
        if area_mach(mid) < area_ratio:
            lo = mid
        else:
            hi = mid
    m_exit = 0.5 * (lo + hi)
    return 1.0 / (1.0 + 0.5 * (gamma - 1.0) * m_exit * m_exit) ** (gamma / (gamma - 1.0))


def engine_operating_thrust(engine: dict[str, Any], ambient_pa: float, throttle: float = 1.0) -> tuple[float, float, float]:
    """Return (thrust_n, mass_flow_kg_s, exit_pressure_pa) mirroring core propulsion.rs."""
    thrust_vac = float(engine.get("thrust_vac", 0.0))
    isp = float(engine.get("isp_vac", 0.0))
    if thrust_vac <= 0.0 or isp <= 0.0:
        return 0.0, 0.0, 0.0
    mdot_full = thrust_vac / (isp * STANDARD_GRAVITY_M_S2)
    area_ratio = float(engine.get("nozzle_area_ratio", 0.0) or 0.0)
    pc_full = float(engine.get("chamber_pressure_pa", 0.0) or 0.0)
    r_exit = float(engine.get("nozzle_exit_radius_m", 0.0) or 0.0)
    gamma = float(engine.get("gamma", 1.2) or 1.2)
    if area_ratio > 1.0 and pc_full > 0.0 and r_exit > 0.0 and gamma > 1.0001:
        ae = math.pi * r_exit * r_exit
        pe_full = pc_full * nozzle_exit_pressure_ratio(area_ratio, gamma)
        ve = (thrust_vac - pe_full * ae) / mdot_full
        mdot = mdot_full * throttle
        pe = pe_full * throttle
        f = mdot * ve + (pe - ambient_pa) * ae
        return max(0.0, f), mdot, pe
    f = thrust_vac * throttle
    return f, mdot_full * throttle, 0.0


class PcwFormatError(ValueError):
    """Raised when a craft package or external craft file is invalid or unsupported."""


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _is_vec3(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 3 and all(_is_num(x) for x in v)


def _is_quat(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 4 and all(_is_num(x) for x in v)


def _is_vec3_obj(v: Any) -> bool:
    return isinstance(v, dict) and all(_is_num(v.get(k)) for k in ("x", "y", "z"))


def _is_vec3_any(v: Any) -> bool:
    return _is_vec3(v) or _is_vec3_obj(v)


def _quat_norm(v: list[Any]) -> float:
    return math.sqrt(sum(float(x) * float(x) for x in v))


def validate_package(package: Any) -> list[str]:
    """Return a list of validation errors. Empty list means the package is valid."""
    errors: list[str] = []
    err = errors.append

    if not isinstance(package, dict):
        return ["package must be a JSON object"]
    if package.get("format") != PCW_CRAFT_FORMAT:
        err(f"format must be '{PCW_CRAFT_FORMAT}', got {package.get('format')!r}")
    craft = package.get("craft")
    if not isinstance(craft, dict):
        return errors + ["craft must be an object"]

    for key in ("name", "label"):
        if not isinstance(craft.get(key), str) or not craft.get(key):
            err(f"craft.{key} must be a non-empty string")
    source = craft.get("source")
    if not isinstance(source, dict):
        err("craft.source must be an object")
    else:
        if source.get("kind") not in VALID_SOURCE_KINDS:
            err(f"craft.source.kind must be one of {sorted(VALID_SOURCE_KINDS)}")
        for k in ("file", "adapter", "version"):
            # file/adapter/version are descriptive; version may be int or null.
            if k in source and source[k] is not None and k != "version" and not isinstance(source[k], str):
                err(f"craft.source.{k} must be a string")
    if craft.get("entity_id") != 1:
        err("craft.entity_id must be 1 (first scenario entity)")
    if craft.get("axes") != "pcw_body_z_down":
        err("craft.axes must be 'pcw_body_z_down'")
    if "coordinate_system" in craft and craft.get("coordinate_system") != "craft_local":
        err("craft.coordinate_system must be 'craft_local' when present")
    if "com_local_m" in craft and not _is_vec3(craft.get("com_local_m")):
        err("craft.com_local_m must be [x, y, z] finite numbers when present")
    if craft.get("units") != "m,kg,s":
        err("craft.units must be 'm,kg,s'")
    for key in ("bounds_min", "bounds_max"):
        if not _is_vec3(craft.get(key)):
            err(f"craft.{key} must be [x, y, z] finite numbers")
    if _is_vec3(craft.get("bounds_min")) and _is_vec3(craft.get("bounds_max")):
        for i, name in enumerate("xyz"):
            if craft["bounds_min"][i] > craft["bounds_max"][i]:
                err(f"craft.bounds_min.{name} > bounds_max.{name}")
    if not _is_vec3(craft.get("com")):
        err("craft.com must be [x, y, z] finite numbers")
    if not _is_num(craft.get("contact_radius_m")) or float(craft["contact_radius_m"]) < 0.0:
        err("craft.contact_radius_m must be a finite number >= 0")

    parts = craft.get("parts")
    if not isinstance(parts, list) or not parts:
        err("craft.parts must be a non-empty array")
        parts = []
    part_positions: list[tuple[float, float, float]] = []
    part_sizes: list[tuple[float, float, float]] = []
    part_uids: list[int] = []
    for i, p in enumerate(parts):
        prefix = f"craft.parts[{i}]"
        if not isinstance(p, dict):
            err(f"{prefix} must be an object")
            continue
        uid = p.get("uid")
        if not isinstance(uid, int) or isinstance(uid, bool) or uid < 0:
            err(f"{prefix}.uid must be a non-negative integer")
            uid = None
        elif uid in part_uids:
            err(f"{prefix}.uid {uid} is duplicated")
        else:
            part_uids.append(uid)
        if not isinstance(p.get("def"), str) or not p.get("def"):
            err(f"{prefix}.def must be a non-empty string")
        if not isinstance(p.get("name"), str) or not p.get("name"):
            err(f"{prefix}.name must be a non-empty string")
        if p.get("category") not in VALID_CATEGORIES:
            err(f"{prefix}.category must be one of {sorted(VALID_CATEGORIES)}")
        if p.get("role") not in VALID_ROLES:
            err(f"{prefix}.role must be one of {sorted(VALID_ROLES)}")
        if not (p.get("stage") is None or (isinstance(p.get("stage"), int) and not isinstance(p.get("stage"), bool) and p.get("stage") >= 0)):
            err(f"{prefix}.stage must be null or a non-negative integer")
        pos = p.get("pos")
        if not _is_vec3(pos):
            err(f"{prefix}.pos must be [x, y, z] finite numbers")
        else:
            part_positions.append((float(pos[0]), float(pos[1]), float(pos[2])))
        rot = p.get("rot")
        if not _is_quat(rot):
            err(f"{prefix}.rot must be [w, x, y, z] finite numbers")
        else:
            n = _quat_norm(rot)
            if abs(n - 1.0) > 1e-3:
                err(f"{prefix}.rot quaternion must be normalized (norm={n:.6f})")
        size = p.get("size")
        if not _is_vec3(size) or any(float(x) <= 0.0 for x in size):
            err(f"{prefix}.size must be [dx, dy, dz] with finite positive numbers")
        else:
            part_sizes.append((float(size[0]), float(size[1]), float(size[2])))
        if not _is_num(p.get("fill")) or not (0.0 <= float(p["fill"]) <= 1.0):
            err(f"{prefix}.fill must be a number in [0, 1]")
        if not isinstance(p.get("render"), bool):
            err(f"{prefix}.render must be a boolean")
        if not (isinstance(p.get("crew"), int) and not isinstance(p.get("crew"), bool) and p.get("crew") >= 0):
            err(f"{prefix}.crew must be a non-negative integer")
        parent = p.get("parent")
        if parent is None:
            pass
        elif not isinstance(parent, int) or isinstance(parent, bool) or parent < 0:
            err(f"{prefix}.parent must be null or a non-negative part uid")
        elif uid is not None and parent == uid:
            err(f"{prefix}.parent cannot reference itself")
        elif parent not in part_uids and any(
            isinstance(q, dict) and q.get("uid") == parent for q in parts
        ):
            pass
        elif parent not in part_uids:
            # If the parent appears later in the array its uid may not be registered yet; defer.
            pass
        if "source_ref" in p and p["source_ref"] is not None and not isinstance(p["source_ref"], dict):
            err(f"{prefix}.source_ref must be an object when present")
        # v4 craft-local fields (optional for legacy packages; required when mvp_visible=true).
        is_v4 = bool(p.get("mvp_visible"))
        if "position_local_m" in p and not _is_vec3(p.get("position_local_m")):
            err(f"{prefix}.position_local_m must be [x, y, z] finite numbers when present")
        if "kind" in p and (not isinstance(p.get("kind"), str) or not p.get("kind")):
            err(f"{prefix}.kind must be a non-empty string when present")
        if is_v4 or "position_local_m" in p:
            if not _is_vec3(p.get("position_local_m")):
                err(f"{prefix}.position_local_m is required for v4 parts")
        if is_v4:
            if not isinstance(p.get("kind"), str) or not p.get("kind"):
                err(f"{prefix}.kind is required when mvp_visible=true")
            if not isinstance(p.get("mvp_visible"), bool):
                err(f"{prefix}.mvp_visible must be a boolean")
            for gk in ("r_bottom_m", "r_top_m", "height_m"):
                if not _is_num(p.get(gk)) or float(p[gk]) <= 0.0:
                    err(f"{prefix}.{gk} must be a positive finite number for v4 parts")
            if "color" in p and not isinstance(p.get("color"), str):
                err(f"{prefix}.color must be a string when present")
            if p.get("kind") == "engine":
                for ek in ("nozzle_length_m", "max_gimbal_deg"):
                    if ek in p and not _is_num(p.get(ek)):
                        err(f"{prefix}.{ek} must be numeric when present")
    # Parent references must resolve to an existing part uid and form a forest (no cycles).
    known_uids = {p.get("uid") for p in parts if isinstance(p, dict)}
    parent_map: dict[Any, Any] = {}
    for i, p in enumerate(parts):
        if isinstance(p, dict) and p.get("parent") is not None:
            if p.get("parent") not in known_uids:
                err(f"craft.parts[{i}].parent references unknown uid {p.get('parent')!r}")
            elif p.get("parent") == p.get("uid"):
                err(f"craft.parts[{i}].parent cannot reference itself")
            else:
                parent_map[p.get("uid")] = p.get("parent")
    for uid in list(parent_map):
        seen: set[Any] = set()
        cur: Any = uid
        while cur in parent_map:
            if cur in seen:
                err(f"craft.parts uid {uid} parent chain contains a cycle")
                break
            seen.add(cur)
            cur = parent_map[cur]

    # Bounds must equal the union of visual bounding boxes.
    if len(part_positions) == len(parts) and len(part_sizes) == len(parts) and parts:
        union_min = [math.inf, math.inf, math.inf]
        union_max = [-math.inf, -math.inf, -math.inf]
        for pos, size in zip(part_positions, part_sizes):
            for axis in range(3):
                union_min[axis] = min(union_min[axis], pos[axis] - size[axis] / 2.0)
                union_max[axis] = max(union_max[axis], pos[axis] + size[axis] / 2.0)
        if _is_vec3(craft.get("bounds_min")):
            for axis, name in enumerate("xyz"):
                if abs(float(craft["bounds_min"][axis]) - union_min[axis]) > 1e-4:
                    err(f"craft.bounds_min.{name} does not match union of part bounding boxes")
        if _is_vec3(craft.get("bounds_max")):
            for axis, name in enumerate("xyz"):
                if abs(float(craft["bounds_max"][axis]) - union_max[axis]) > 1e-4:
                    err(f"craft.bounds_max.{name} does not match union of part bounding boxes")

    stages = craft.get("stages")
    if not isinstance(stages, list):
        err("craft.stages must be an array")
    else:
        n_parts = len(parts)
        for si, st in enumerate(stages):
            if not isinstance(st, dict) or not isinstance(st.get("index"), int) or isinstance(st.get("index"), bool) or st.get("index") < 0:
                err(f"craft.stages[{si}].index must be a non-negative integer")
                continue
            sp = st.get("parts")
            if not isinstance(sp, list) or any(not isinstance(u, int) or isinstance(u, bool) or u not in known_uids for u in sp):
                err(f"craft.stages[{si}].parts must be an array of valid part uids")
    warnings = craft.get("warnings")
    if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
        err("craft.warnings must be an array of strings")
    if "source_meta" in craft and not isinstance(craft.get("source_meta"), dict):
        err("craft.source_meta must be an object")
    # v3 explicit connection list (optional for legacy packages; new saves always include it).
    connections = craft.get("connections")
    if connections is not None:
        if not isinstance(connections, list):
            err("craft.connections must be an array when present")
        else:
            conn_children: set[Any] = set()
            for ci, cn in enumerate(connections):
                cprefix = f"craft.connections[{ci}]"
                if not isinstance(cn, dict):
                    err(f"{cprefix} must be an object")
                    continue
                pu, cu = cn.get("parent_uid"), cn.get("child_uid")
                if not isinstance(pu, int) or isinstance(pu, bool) or pu not in known_uids:
                    err(f"{cprefix}.parent_uid must reference an existing part uid")
                if not isinstance(cu, int) or isinstance(cu, bool) or cu not in known_uids:
                    err(f"{cprefix}.child_uid must reference an existing part uid")
                if not isinstance(cn.get("parent_node"), str) or not cn.get("parent_node"):
                    err(f"{cprefix}.parent_node must be a non-empty string")
                if not isinstance(cn.get("child_node"), str) or not cn.get("child_node"):
                    err(f"{cprefix}.child_node must be a non-empty string")
                if "kind" in cn:
                    if cn.get("kind") not in {"stack", "interior"}:
                        err(f"{cprefix}.kind must be 'stack' or 'interior'")
                elif cn.get("type") not in {"stack", "interior"}:
                    err(f"{cprefix}.type must be 'stack' or 'interior'")
                if "type" in cn and cn.get("type") not in {"stack", "interior"}:
                    err(f"{cprefix}.type must be 'stack' or 'interior'")
                conn_children.add(cu)
            # Every non-root part should have exactly one connection entry.
            for i, p in enumerate(parts):
                if isinstance(p, dict) and p.get("parent") is not None and p.get("uid") not in conn_children:
                    err(f"craft.parts[{i}] uid {p.get('uid')} has no connections entry")
    # Optional normalized stage plan (shared v2 contract).
    stage_plan = craft.get("stage_plan")
    if stage_plan is not None:
        if not isinstance(stage_plan, list):
            err("craft.stage_plan must be an array when present")
        else:
            part_roles = {p.get("uid"): (p.get("role") if isinstance(p, dict) else None) for p in parts}
            for si, st in enumerate(stage_plan):
                prefix = f"craft.stage_plan[{si}]"
                if not isinstance(st, dict):
                    err(f"{prefix} must be an object")
                    continue
                if st.get("index") != si:
                    err(f"{prefix}.index must equal its array position {si} (continuous from 0)")
                if not isinstance(st.get("name"), str):
                    err(f"{prefix}.name must be a string")
                actions = st.get("actions")
                if not isinstance(actions, list) or not actions:
                    err(f"{prefix}.actions must be a non-empty array")
                    continue
                for ai, act in enumerate(actions):
                    aprefix = f"{prefix}.actions[{ai}]"
                    if not isinstance(act, dict):
                        err(f"{aprefix} must be an object")
                        continue
                    atype = act.get("type")
                    if atype not in {"ignite_engines", "shutdown_engines", "deploy_parachute", "jettison"}:
                        err(f"{aprefix}.type must be ignite_engines/shutdown_engines/deploy_parachute/jettison")
                    if not isinstance(act.get("label", ""), str):
                        err(f"{aprefix}.label must be a string")
                    aparts = act.get("parts")
                    if not isinstance(aparts, list) or not aparts or any(
                        not isinstance(u, int) or isinstance(u, bool) or u not in known_uids for u in aparts
                    ):
                        err(f"{aprefix}.parts must be a non-empty array of valid part uids")
                        continue
                    for u in aparts:
                        role = part_roles.get(u)
                        if atype in {"ignite_engines", "shutdown_engines"} and role != "engine":
                            err(f"{aprefix}.parts uid {u} is not an engine part (role={role!r})")
                        if atype == "deploy_parachute" and role != "parachute":
                            err(f"{aprefix}.parts uid {u} is not a parachute part (role={role!r})")

    scenario = package.get("scenario")
    if not isinstance(scenario, dict):
        err("package.scenario must be an embedded scenario object")
        return errors
    if not isinstance(scenario.get("name"), str) or not scenario.get("name"):
        err("scenario.name must be a non-empty string")
    if not _is_num(scenario.get("dt_core")) or float(scenario["dt_core"]) <= 0.0:
        err("scenario.dt_core must be a positive finite number")
    frames = scenario.get("frames")
    if not isinstance(frames, list):
        err("scenario.frames must be an array")
        frames = []
    frame_names = {f.get("name") for f in frames if isinstance(f, dict)}
    entities = scenario.get("entities")
    if not isinstance(entities, list) or not entities:
        err("scenario.entities must be a non-empty array")
        return errors
    if not isinstance(scenario.get("domains"), dict):
        err("scenario.domains must be an object")
    if "commands" in scenario and not isinstance(scenario.get("commands"), list):
        err("scenario.commands must be an array")
    ent = entities[0]
    if not isinstance(ent, dict):
        err("scenario.entities[0] must be an object")
        return errors
    if ent.get("kind", "vessel") != "vessel":
        err("scenario.entities[0].kind must be 'vessel' for the main craft")
    if stage_plan is not None and ent.get("stage_plan") != stage_plan:
        err("scenario.entities[0].stage_plan must match craft.stage_plan")
    if stage_plan is None and ent.get("stage_plan") is not None:
        err("scenario.entities[0].stage_plan present but craft.stage_plan is missing")
    if ent.get("frame") not in frame_names:
        err("scenario.entities[0].frame must reference a frame defined in scenario.frames")
    s_parts = ent.get("parts")
    if not isinstance(s_parts, list) or len(s_parts) != len(parts):
        err("scenario.entities[0].parts must have the same length/order as craft.parts")
    else:
        for i, sp in enumerate(s_parts):
            if not isinstance(sp, dict):
                err(f"scenario.entities[0].parts[{i}] must be an object")
                continue
            if i < len(parts):
                if sp.get("def") != parts[i].get("def"):
                    err(f"scenario.entities[0].parts[{i}].def must match craft.parts[{i}].def")
                if sp.get("parent") != parts[i].get("parent"):
                    err(f"scenario.entities[0].parts[{i}].parent must match craft.parts[{i}].parent")
                if _is_num(parts[i].get("fill")) and _is_num(sp.get("fill")):
                    if abs(float(sp["fill"]) - float(parts[i]["fill"])) > 1e-9:
                        err(f"scenario.entities[0].parts[{i}].fill must match craft.parts[{i}].fill")
            if not _is_vec3_any(sp.get("pos")):
                err(f"scenario.entities[0].parts[{i}].pos must be [x, y, z] or {{x, y, z}}")
            if "overrides" in sp and sp["overrides"] is not None and not isinstance(sp["overrides"], dict):
                err(f"scenario.entities[0].parts[{i}].overrides must be an object")
    tags = ent.get("tags")
    if not isinstance(tags, dict) or "contact_radius" not in tags:
        err("scenario.entities[0].tags.contact_radius is required")
    else:
        try:
            tag_radius = float(tags["contact_radius"])
            if not math.isfinite(tag_radius):
                raise ValueError
            if _is_num(craft.get("contact_radius_m")) and abs(tag_radius - float(craft["contact_radius_m"])) > 1e-4:
                err("scenario.entities[0].tags.contact_radius must match craft.contact_radius_m")
        except (TypeError, ValueError):
            err("scenario.entities[0].tags.contact_radius must be a numeric string")
    if not _is_vec3_obj(ent.get("pos")):
        err("scenario.entities[0].pos must be an object with numeric x/y/z")
    return errors


def validate(package: Any) -> None:
    """Raise :class:`PcwFormatError` if the package is invalid."""
    errors = validate_package(package)
    if errors:
        raise PcwFormatError("invalid pcw.craft/1 package: " + "; ".join(errors))


def load_package(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise PcwFormatError(f"package file not found: {p}") from exc
    except json.JSONDecodeError as exc:
        raise PcwFormatError(f"{p}: invalid JSON: {exc}") from exc
    validate(data)
    return data


def write_package(package: dict[str, Any], path: str | Path) -> None:
    validate(package)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def stage_plan_warnings(package: Any) -> list[str]:
    """Non-fatal runtime limitations of a package's stage_plan (e.g. jettison is skipped)."""
    out: list[str] = []
    if not isinstance(package, dict):
        return out
    craft = package.get("craft") if isinstance(package.get("craft"), dict) else {}
    plan = craft.get("stage_plan")
    if not isinstance(plan, list):
        return out
    for st in plan:
        if not isinstance(st, dict):
            continue
        idx = st.get("index")
        for act in st.get("actions") or []:
            if not isinstance(act, dict):
                continue
            if act.get("type") == "jettison":
                out.append(
                    f"jettison_not_simulated: stage {idx} action 'jettison' parts {act.get('parts')} "
                    "is not physically simulated; runtime emits StageActionSkipped and continues"
                )
    return out


def summarize_package(package: dict[str, Any]) -> dict[str, Any]:
    """Offline summary mirroring core v2 nominal PartDef facts (no JNO mass calibration)."""
    craft = package.get("craft", {})
    scenario = package.get("scenario", {})
    parts = craft.get("parts", [])
    s_parts = ((scenario.get("entities") or [{}])[0] or {}).get("parts") or []
    dry_total = 0.0
    prop_capacity = 0.0
    prop_current = 0.0
    resolved_all = True
    engines: list[dict[str, Any]] = []
    for i, p in enumerate(parts):
        sp = s_parts[i] if i < len(s_parts) and isinstance(s_parts[i], dict) else {}
        ov = sp.get("overrides") if isinstance(sp.get("overrides"), dict) else {}
        fill = float(p.get("fill", 1.0))
        if p.get("mvp_visible") or p.get("def") in {"ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"}:
            kind = p.get("kind") or {"ctrl_uncrewed": "controller", "tank_steel_kerolox": "tank", "engine_kerolox_liquid": "engine"}.get(p.get("def"), "")
            rb = float(p.get("r_bottom_m", 1.0))
            rt = float(p.get("r_top_m", 1.0))
            h = float(p.get("height_m", 1.0))
            if kind == "controller":
                dry = v4_ctrl_dry_mass(rb, rt, h)
                dry_total += dry
            elif kind == "tank":
                dry, cap_kg = v4_tank_props(rb, rt, h)
                dry_total += dry
                prop_capacity += cap_kg
                prop_current += cap_kg * fill
            elif kind == "engine":
                nozzle_len = float(p.get("nozzle_length_m", V4_ENGINE_NOZZLE_REF_M))
                exit_r = float(V4_ENGINE_DEFAULTS["nozzle_exit_radius_m"])
                dry = V4_ENGINE_FIXED_BASE_KG + v4_engine_nozzle_mass(nozzle_len, exit_r)
                dry_total += dry
                eta = v4_engine_divergence_eta(nozzle_len, exit_r, float(V4_ENGINE_DEFAULTS["nozzle_area_ratio"]))
                eng = dict(V4_ENGINE_DEFAULTS)
                eng["thrust_vac"] = float(V4_ENGINE_DEFAULTS["thrust_vac"]) * eta
                eng["isp_vac"] = float(V4_ENGINE_DEFAULTS["isp_vac"]) * eta
                eng["nozzle_length_m"] = nozzle_len
                eng["gimbal_max_deg"] = float(p.get("max_gimbal_deg", 8.0))
                eng["gimbal_max_rate_deg_s"] = float(p.get("gimbal_rate_deg_s", 18.0))
                eng["min_throttle"] = float(p.get("min_throttle", 0.05))
                engines.append(eng)
            else:
                resolved_all = False
            continue
        ref = OFFLINE_REFERENCE_DEFS.get(p.get("def"), {})
        dry = ov.get("dry_mass", ref.get("dry_mass"))
        if dry is None:
            resolved_all = False
            dry = 0.0
        dry_total += float(dry)
        base_res = ref.get("resources", {})
        ov_res = ov.get("resources") if isinstance(ov.get("resources"), dict) else {}
        for kind, base in base_res.items():
            ro = ov_res.get(kind, {}) if isinstance(ov_res.get(kind), dict) else {}
            cap = float(ro.get("capacity", base.get("capacity", 0.0)))
            dens = float(ro.get("density", base.get("density", 1.0)))
            if dens > 0.0:
                prop_capacity += cap * dens
                prop_current += cap * dens * fill
        for kind, ro in ov_res.items():
            if kind in base_res or not isinstance(ro, dict) or "capacity" not in ro:
                continue
            dens = float(ro.get("density", 1.0))
            if dens > 0.0:
                prop_capacity += float(ro["capacity"]) * dens
                prop_current += float(ro["capacity"]) * dens * fill
        base_engine = ref.get("engine")
        ov_eng = ov.get("engine") if isinstance(ov.get("engine"), dict) else {}
        if base_engine is not None or ov_eng:
            eng = dict(base_engine or {})
            eng.update({k: v for k, v in ov_eng.items() if v is not None})
            engines.append(eng)
    sea_pa = SEA_LEVEL_PRESSURE_PA
    atmo = (scenario.get("domains") or {}).get("atmosphere") if isinstance(scenario.get("domains"), dict) else None
    if isinstance(atmo, dict) and _is_num(atmo.get("sea_level_pressure_pa")):
        sea_pa = float(atmo["sea_level_pressure_pa"])
    thrust_vac = 0.0
    thrust_sl = 0.0
    mdot_sum = 0.0
    for eng in engines:
        fv, md, _ = engine_operating_thrust(eng, 0.0, 1.0)
        fs, _, _ = engine_operating_thrust(eng, sea_pa, 1.0)
        thrust_vac += fv
        thrust_sl += fs
        mdot_sum += md
    g0 = STANDARD_GRAVITY_M_S2
    isp_vac = thrust_vac / (mdot_sum * g0) if mdot_sum > 0 else 0.0
    isp_sl = thrust_sl / (mdot_sum * g0) if mdot_sum > 0 else 0.0
    wet = dry_total + prop_capacity
    twr = thrust_sl / (wet * g0) if wet > 0 else 0.0
    dv = isp_vac * g0 * math.log(wet / dry_total) if dry_total > 0 and wet >= dry_total and isp_vac > 0 else 0.0
    warnings = craft.get("warnings", [])
    return {
        "format": package.get("format"),
        "name": craft.get("name"),
        "label": craft.get("label"),
        "source": craft.get("source"),
        "part_count": len(parts),
        "parts": [
            {
                "uid": p.get("uid"),
                "def": p.get("def"),
                "name": p.get("name"),
                "category": p.get("category"),
                "role": p.get("role"),
                "parent": p.get("parent"),
                "size": p.get("size"),
                "fill": p.get("fill"),
                "render": p.get("render"),
                "crew": p.get("crew"),
            }
            for p in parts
            if isinstance(p, dict)
        ],
        "warnings_count": len(warnings),
        "warnings": warnings,
        "stage_plan": craft.get("stage_plan"),
        "stage_plan_warnings": stage_plan_warnings(package),
        "wet_mass_kg": wet if resolved_all else None,
        "dry_mass_kg": dry_total if resolved_all else None,
        "propellant_kg": prop_current if resolved_all else None,
        "propellant_capacity_kg": prop_capacity if resolved_all else None,
        "engine_count": len(engines),
        "total_thrust_vac_n": thrust_vac,
        "total_thrust_sl_n": thrust_sl,
        "isp_vac_s": isp_vac,
        "isp_sl_s": isp_sl,
        "twr_sea_level": twr,
        "delta_v_vac_m_s": dv,
        "contact_radius_m": craft.get("contact_radius_m"),
        "bounds_min": craft.get("bounds_min"),
        "bounds_max": craft.get("bounds_max"),
        "com": craft.get("com"),
        "scenario_name": scenario.get("name"),
    }