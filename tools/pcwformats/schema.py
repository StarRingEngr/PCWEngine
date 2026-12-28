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
VALID_ROLES = {"command", "tank", "engine", "parachute", "crew", "structure", "unknown"}
VALID_SOURCE_KINDS = {"native", "jno-xml", "scenario"}

# Offline fallback mirror of the five native PartDefs introduced for the JNO bridge benchmark.
# The authoritative source of PartDef facts is the Rust core (Query::PartCatalog); this mirror
# exists only so `pcwformats inspect` can print a mass/thrust summary without spawning the engine.
# Keep in sync with crates/pcw-core/src/builder.rs (covered by tests).
OFFLINE_REFERENCE_DEFS: dict[str, dict[str, Any]] = {
    "capsule_mk2": {
        "dry_mass": 600.0,
        "size": [2.0, 2.0, 2.9],
        "category": "command",
        "role": "command",
        "resources": {"propellant": {"capacity": 1000.0, "density": 1.0}, "power": {"capacity": 3.6e6, "density": 0.0}},
        "engine": None,
    },
    "fuel_tank_medium": {
        "dry_mass": 550.0,
        "size": [2.0, 2.0, 3.5],
        "category": "fuel",
        "role": "tank",
        "resources": {"propellant": {"capacity": 6000.0, "density": 1.0}},
        "engine": None,
    },
    "engine_chem_m2": {
        "dry_mass": 780.0,
        "size": [1.8, 1.8, 2.9],
        "category": "engine",
        "role": "engine",
        "resources": {},
        "engine": {"thrust_vac": 156000.0, "isp_vac": 253.0, "propellant": "propellant"},
    },
    "parachute_canister": {
        "dry_mass": 120.0,
        "size": [0.7, 0.7, 0.35],
        "category": "structure",
        "role": "parachute",
        "resources": {},
        "engine": None,
    },
    "crew_member": {
        "dry_mass": 80.0,
        "size": [0.4, 0.4, 0.9],
        "category": "command",
        "role": "crew",
        "resources": {},
        "engine": None,
    },
}
OFFLINE_REFERENCE_DEFS["crew_member"]["render"] = False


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
    for i, p in enumerate(parts):
        prefix = f"craft.parts[{i}]"
        if not isinstance(p, dict):
            err(f"{prefix} must be an object")
            continue
        if p.get("uid") != i:
            err(f"{prefix}.uid must equal its array index {i}")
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
        elif not isinstance(parent, int) or isinstance(parent, bool) or parent < 0 or parent >= i:
            err(f"{prefix}.parent must be null or an integer in [0, {i - 1}] (parent < uid)")
        if "source_ref" in p and p["source_ref"] is not None and not isinstance(p["source_ref"], dict):
            err(f"{prefix}.source_ref must be an object when present")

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
            if not isinstance(sp, list) or any(not isinstance(u, int) or isinstance(u, bool) or u < 0 or u >= n_parts for u in sp):
                err(f"craft.stages[{si}].parts must be an array of valid part uids")
    warnings = craft.get("warnings")
    if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
        err("craft.warnings must be an array of strings")
    if "source_meta" in craft and not isinstance(craft.get("source_meta"), dict):
        err("craft.source_meta must be an object")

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


def summarize_package(package: dict[str, Any]) -> dict[str, Any]:
    """Offline summary: mass/thrust estimates from scenario overrides + reference def mirror."""
    craft = package.get("craft", {})
    scenario = package.get("scenario", {})
    parts = craft.get("parts", [])
    s_parts = ((scenario.get("entities") or [{}])[0] or {}).get("parts") or []
    dry_total = 0.0
    prop_capacity = 0.0
    prop_current = 0.0
    thrust = 0.0
    isp = 0.0
    engine_count = 0
    resolved_all = True
    for i, p in enumerate(parts):
        sp = s_parts[i] if i < len(s_parts) and isinstance(s_parts[i], dict) else {}
        ov = sp.get("overrides") if isinstance(sp.get("overrides"), dict) else {}
        ref = OFFLINE_REFERENCE_DEFS.get(p.get("def"), {})
        dry = ov.get("dry_mass", ref.get("dry_mass"))
        if dry is None:
            resolved_all = False
            dry = 0.0
        dry_total += float(dry)
        fill = float(p.get("fill", 1.0))
        base_res = ref.get("resources", {})
        ov_res = ov.get("resources") if isinstance(ov.get("resources"), dict) else {}
        for kind, base in base_res.items():
            ro = ov_res.get(kind, {}) if isinstance(ov_res.get(kind), dict) else {}
            cap = float(ro.get("capacity", base.get("capacity", 0.0)))
            dens = float(ro.get("density", base.get("density", 1.0)))
            prop_capacity += cap * dens
            prop_current += cap * dens * fill
        for kind, ro in ov_res.items():
            if kind in base_res or not isinstance(ro, dict) or "capacity" not in ro:
                continue
            dens = float(ro.get("density", 1.0))
            prop_capacity += float(ro["capacity"]) * dens
            prop_current += float(ro["capacity"]) * dens * fill
        engine = ref.get("engine")
        ov_eng = ov.get("engine") if isinstance(ov.get("engine"), dict) else {}
        if engine is not None or ov_eng:
            engine_count += 1
            eng = dict(engine or {})
            eng.update({k: v for k, v in ov_eng.items() if v is not None})
            thrust += float(eng.get("thrust_vac", 0.0))
            isp = max(isp, float(eng.get("isp_vac", 0.0)))
    wet = dry_total + prop_capacity
    g0 = 9.80665
    twr = thrust / (wet * g0) if wet > 0 else 0.0
    dv = isp * g0 * math.log(wet / dry_total) if dry_total > 0 and wet >= dry_total and isp > 0 else 0.0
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
        "wet_mass_kg": wet if resolved_all else None,
        "dry_mass_kg": dry_total if resolved_all else None,
        "propellant_kg": prop_current if resolved_all else None,
        "propellant_capacity_kg": prop_capacity if resolved_all else None,
        "engine_count": engine_count,
        "total_thrust_vac_n": thrust,
        "isp_vac_s": isp,
        "twr_sea_level": twr,
        "delta_v_vac_m_s": dv,
        "contact_radius_m": craft.get("contact_radius_m"),
        "bounds_min": craft.get("bounds_min"),
        "bounds_max": craft.get("bounds_max"),
        "com": craft.get("com"),
        "scenario_name": scenario.get("name"),
    }