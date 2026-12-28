"""JNO raw document -> native ``pcw.craft/1`` package compiler.

Pipeline (all native-shape decisions happen here; core knows only native defs + overrides):

1. Parse connections/bodies -> parent tree (rootPart, min-id/heap topological order, cycle and
   disconnected-component fallback).
2. Convert JNO Y-up coordinates + Euler rotations into PCW body axes (+Z down) without mirroring.
3. Calibrate masses: JNO mass unit = 0.1 t; FuelTank capacity/fuel = litres; fuel mass via
   density table; rigid-body dry mass distributed across parts using explicit masses + shell area.
4. Estimate visual sizes and stack layout; compute bounds / COM / contact radius.
5. Emit the fixed ``pcw.craft/1`` contract and an embedded runnable PCW scenario (Earth pad,
   launch attitude copied from ``rocket_first_flight.json``).
"""

from __future__ import annotations

import copy
import hashlib
import heapq
import json
import math
from collections import deque
from pathlib import Path
from typing import Any

from ..schema import PCW_CRAFT_FORMAT, PcwFormatError, validate_package
from . import mapping
from .parser import JnoDocument, RawPart, parse_file

ADAPTER_ID = "jno-xml@1"

# Earth launch-site frame copied from scenarios/rocket_first_flight.json (Earth at origin,
# vehicle starts at +X surface point; attitude maps body +Z (down) to -X (nadir)).
EARTH_RADIUS_M = 6371000.0
EARTH_MU = 398600441800000.0
EARTH_SOI_RADIUS_M = 924000000.0
EARTH_ROTATION_RATE = 0.000072921159
LAUNCH_ATTITUDE = {"w": 0.7071067811865476, "x": 0.0, "y": -0.7071067811865476, "z": 0.0}
DT_CORE_S = 0.05

Earth_FRAME = {
    "name": "Earth",
    "kind": "planet",
    "parent": None,
    "mu": EARTH_MU,
    "radius": EARTH_RADIUS_M,
    "soi_radius": EARTH_SOI_RADIUS_M,
    "pos": {"x": 0.0, "y": 0.0, "z": 0.0},
    "vel": {"x": 0.0, "y": 0.0, "z": 0.0},
    "rotation_rate": EARTH_ROTATION_RATE,
}

LAUNCH_DOMAINS = {
    "ground": {
        "body": "Earth",
        "friction_mu": 0.3,
        "landed_speed_threshold": 5.0,
        "restitution": 0.0,
        "step_ticks": 1,
    },
    "orbit": {"include_perturbations": False, "integrator": "rk4", "step_ticks": 1},
    "propulsion": {"step_ticks": 1},
    "structure": {"step_ticks": 1},
    "thermal": {"max_internal_dt": 0.5, "step_ticks": 10},
}

BENCHMARK_TYPE_SET = {"CommandPod4", "Parachute1", "Fuselage1", "RocketEngine1", "Eva"}


def _r9(x: float) -> float:
    v = round(float(x), 9)
    return 0.0 if v == 0.0 else v


def _vec3_json(v: tuple[float, float, float] | list[float]) -> dict[str, float]:
    return {"x": _r9(v[0]), "y": _r9(v[1]), "z": _r9(v[2])}


# --------------------------------------------------------------------------- quaternions
def _quat_mul(a: list[float], b: list[float]) -> list[float]:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return [
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ]


def _quat_conj(q: list[float]) -> list[float]:
    return [q[0], -q[1], -q[2], -q[3]]


def _quat_norm(q: list[float]) -> list[float]:
    n = math.sqrt(sum(c * c for c in q))
    if n == 0.0:
        return [1.0, 0.0, 0.0, 0.0]
    return [c / n for c in q]


def _quat_from_axis_angle(axis: str, deg: float) -> list[float]:
    rad = math.radians(deg) * 0.5
    s = math.sin(rad)
    c = math.cos(rad)
    if axis == "x":
        return [c, s, 0.0, 0.0]
    if axis == "y":
        return [c, 0.0, s, 0.0]
    return [c, 0.0, 0.0, s]


def euler_deg_to_quat_jno(euler: tuple[float, float, float]) -> list[float]:
    """Unity-style Euclidean angles (degrees): quaternion q = qY(y) * qX(x) * qZ(z)."""
    x, y, z = euler
    return _quat_norm(_quat_mul(_quat_mul(_quat_from_axis_angle("y", y), _quat_from_axis_angle("x", x)), _quat_from_axis_angle("z", z)))


def quat_jno_to_pcw(q_jno: list[float]) -> list[float]:
    """Conjugate by the +Y-up -> +Z-down basis rotation (rotation of -90 deg about X)."""
    q_map = _quat_from_axis_angle("x", -90.0)
    q = _quat_mul(_quat_mul(q_map, q_jno), _quat_conj(q_map))
    return [_r9(c) for c in _quat_norm(q)]


def quat_pcw_to_quat_jno(q_pcw: list[float]) -> list[float]:
    q_map = _quat_from_axis_angle("x", -90.0)
    return _quat_norm(_quat_mul(_quat_mul(_quat_conj(q_map), q_pcw), q_map))


def rotation_to_quat_pcw(euler_deg_jno: tuple[float, float, float]) -> list[float]:
    if all(abs(v) < 1e-12 for v in euler_deg_jno):
        return [1.0, 0.0, 0.0, 0.0]
    return quat_jno_to_pcw(euler_deg_to_quat_jno(euler_deg_jno))


def is_identity_rotation(euler_deg_jno: tuple[float, float, float]) -> bool:
    # Treat 360-degree multiples as identity as well.
    for v in euler_deg_jno:
        m = math.fmod(abs(float(v)), 360.0)
        if m > 1e-9 and abs(m - 360.0) > 1e-9:
            return False
    return True


# --------------------------------------------------------------------------- helpers
def map_jno_position(pos_jno: tuple[float, float, float]) -> tuple[float, float, float]:
    """JNO Y-up position -> PCW body axes (+Z down), preserving handedness (no mirror).

    PCW x = JNO x, PCW y = JNO z, PCW z = -JNO y. Determinant is +1 (rotation -90 deg about X).
    """
    x, y, z = pos_jno
    return (float(x), float(z), -float(y))


def _add_warning(warnings: list[str], text: str) -> None:
    if text not in warnings:
        warnings.append(text)


def _float_or(text: str | None, default: float) -> float:
    try:
        v = float(text)  # type: ignore[arg-type]
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _int_or_none(text: str | None) -> int | None:
    if text is None or str(text).strip() == "":
        return None
    try:
        return int(float(str(text)))
    except ValueError:
        return None


# --------------------------------------------------------------------------- topology
def _order_parts(
    doc: JnoDocument, warnings: list[str]
) -> tuple[list[RawPart], dict[int, RawPart], dict[int, int], dict[int, int | None], dict[int, int | None]]:
    """Return ordered unique parts, by-id map, uid map, parent-source map, parent-uid map."""
    by_id: dict[int, RawPart] = {}
    for p in doc.parts:
        if p.id in by_id:
            _add_warning(warnings, f"duplicate_part_id_ignored: duplicate id {p.id} dropped after first occurrence")
            continue
        by_id[p.id] = p
    if not by_id:
        raise PcwFormatError(f"{doc.path}: craft has no parts")

    roots = [p.id for p in doc.parts if p.root and p.id in by_id]
    if len(roots) > 1:
        _add_warning(warnings, f"multiple_root_parts: rootPart=true on ids {roots}; using {roots[0]}")
    if roots:
        primary_root = roots[0]
    else:
        primary_root = min(by_id)
        _add_warning(warnings, f"missing_root_part: no rootPart=true; using smallest part id {primary_root}")

    adj: dict[int, list[tuple[int, int, int]]] = {pid: [] for pid in by_id}
    valid_edges = 0
    for conn in doc.connections:
        a, b = conn.part_a, conn.part_b
        if a is None or b is None or a not in by_id or b not in by_id:
            _add_warning(warnings, f"invalid_connection: partA={a} partB={b} references missing part; ignored")
            continue
        if a == b:
            _add_warning(warnings, f"self_connection: part {a} connected to itself; ignored")
            continue
        adj[a].append((conn.index, b, conn.index))
        adj[b].append((conn.index, a, conn.index))
        valid_edges += 1

    parent_src: dict[int, int | None] = {}
    comp_roots: list[int] = [primary_root]
    visited: set[int] = {primary_root}
    queue: deque[int] = deque([primary_root])
    while queue:
        node = queue.popleft()
        for _, nbr, _ in sorted(adj[node]):
            if nbr in visited:
                continue
            visited.add(nbr)
            parent_src[nbr] = node
            queue.append(nbr)
    parent_src[primary_root] = None
    remaining = sorted(pid for pid in by_id if pid not in visited)
    for rid in remaining:
        if rid in visited:
            continue
        _add_warning(warnings, f"disconnected_component: part id {rid} is not connected to the root; rooted separately")
        comp_roots.append(rid)
        parent_src[rid] = None
        visited.add(rid)
        queue = deque([rid])
        while queue:
            node = queue.popleft()
            for _, nbr, _ in sorted(adj[node]):
                if nbr in visited:
                    continue
                visited.add(nbr)
                parent_src[nbr] = node
                queue.append(nbr)
    if valid_edges > len(by_id) - len(comp_roots):
        _add_warning(
            warnings,
            f"connection_cycle_or_redundant_edge: {valid_edges} edges for {len(by_id)} parts across "
            f"{len(comp_roots)} component(s); extra edges ignored when deriving the parent tree",
        )

    children: dict[int, list[int]] = {pid: [] for pid in by_id}
    for pid, par in parent_src.items():
        if par is not None:
            children[par].append(pid)
    heap: list[int] = list(comp_roots)
    heapq.heapify(heap)
    ordered_ids: list[int] = []
    while heap:
        pid = heapq.heappop(heap)
        ordered_ids.append(pid)
        for ch in children[pid]:
            heapq.heappush(heap, ch)
    if len(ordered_ids) != len(by_id):  # pragma: no cover - defensive; spanning tree is acyclic
        raise PcwFormatError(f"{doc.path}: failed to derive acyclic parent ordering")
    uid_of = {pid: idx for idx, pid in enumerate(ordered_ids)}
    parent_uid = {pid: (uid_of[parent_src[pid]] if parent_src[pid] is not None else None) for pid in ordered_ids}
    ordered = [by_id[pid] for pid in ordered_ids]
    return ordered, by_id, uid_of, parent_src, parent_uid


# --------------------------------------------------------------------------- mass model
def _extract_fuel(part: RawPart, default_fuel_type: str | None) -> dict[str, Any]:
    ft = part.children.get("FuelTank")
    if not ft:
        return {"capacity_l": 0.0, "fuel_l": 0.0, "fuel_type": None, "density": 0.0, "capacity_kg": 0.0, "fuel_kg": 0.0, "fill": 1.0}
    cap_l = max(0.0, _float_or(ft.get("capacity"), 0.0))
    fuel_l = max(0.0, _float_or(ft.get("fuel"), 0.0))
    fuel_type = ft.get("fuelType") or default_fuel_type
    density = mapping.fuel_density(fuel_type)
    fill = min(max(fuel_l / cap_l, 0.0), 1.0) if cap_l > 0 else 1.0
    return {
        "capacity_l": cap_l,
        "fuel_l": fuel_l,
        "fuel_type": fuel_type,
        "density": density,
        "capacity_kg": cap_l * density,
        "fuel_kg": fuel_l * density,
        "fill": fill,
    }


def _engine_fuel_type(part: RawPart) -> str | None:
    eng = part.children.get("RocketEngine")
    if eng and eng.get("fuelType"):
        return eng["fuelType"]
    return None


def _distribute_body_dry(
    body_pids: list[int],
    parts: dict[int, RawPart],
    mappings: dict[int, mapping.PartMapping],
    sizes: dict[int, tuple[float, float, float]],
    fuel_by_pid: dict[int, dict[str, Any]],
    body_mass_jno: float | None,
    warnings: list[str],
    body_label: str,
) -> dict[int, float]:
    if not body_pids:
        return {}
    explicit: dict[int, float] = {}
    weights: dict[int, float] = {}
    non_explicit: list[int] = []
    for pid in body_pids:
        part = parts[pid]
        exp = mapping.explicit_dry_mass_kg(part)
        if exp is not None:
            explicit[pid] = exp
        else:
            non_explicit.append(pid)
            weights[pid] = mapping.structural_weight_estimate(part, mappings[pid], sizes[pid])
    fuel_sum = sum(fuel_by_pid[pid]["fuel_kg"] for pid in body_pids)
    estimated_total = sum(explicit.values()) + sum(weights[pid] for pid in non_explicit)
    if estimated_total <= 0:
        estimated_total = 100.0 * len(body_pids)
        for pid in non_explicit or body_pids:
            weights.setdefault(pid, 100.0)
    if body_mass_jno is not None and body_mass_jno > 0.0:
        body_mass_kg = body_mass_jno * mapping.JNO_MASS_UNIT_KG
        if body_mass_kg >= fuel_sum - 1e-6:
            target_dry = max(0.0, body_mass_kg - fuel_sum)
        else:
            _add_warning(
                warnings,
                f"body_mass_inconsistent: {body_label} mass {body_mass_kg:.3f} kg is smaller than fuel mass "
                f"{fuel_sum:.3f} kg; dry mass estimated from part heuristics",
            )
            target_dry = estimated_total
    else:
        target_dry = estimated_total
    if target_dry <= 0.0:
        target_dry = estimated_total
    dry: dict[int, float] = {}
    sum_explicit = sum(explicit.values())
    if sum_explicit > target_dry and sum_explicit > 0.0:
        factor = target_dry / sum_explicit
        for pid, val in explicit.items():
            dry[pid] = val * factor
        for pid in non_explicit:
            dry[pid] = 0.0
        return dry
    for pid, val in explicit.items():
        dry[pid] = val
    remaining = max(0.0, target_dry - sum_explicit)
    if non_explicit:
        wsum = sum(weights[pid] for pid in non_explicit)
        if wsum > 0.0:
            for pid in non_explicit:
                dry[pid] = remaining * weights[pid] / wsum
        else:
            for pid in non_explicit:
                dry[pid] = remaining / len(non_explicit)
    elif body_pids:
        # Only explicit parts: put any remainder on the last part so total dry stays aligned.
        dry[body_pids[-1]] = dry.get(body_pids[-1], 0.0) + remaining
    return dry


# --------------------------------------------------------------------------- visual layout
def _is_benchmark_layout(ordered: list[RawPart]) -> bool:
    return len(ordered) == 5 and {p.part_type for p in ordered} == BENCHMARK_TYPE_SET


def _benchmark_stack_positions(
    ordered: list[RawPart],
    sizes: dict[int, tuple[float, float, float]],
    root_attrs: dict[str, str],
) -> dict[int, tuple[float, float, float]]:
    by_type = {p.part_type: p for p in ordered}
    pod, chute, tank, engine, crew = (
        by_type["CommandPod4"],
        by_type["Parachute1"],
        by_type["Fuselage1"],
        by_type["RocketEngine1"],
        by_type["Eva"],
    )
    min_y = None
    raw_min = root_attrs.get("initialBoundsMin", "")
    if raw_min:
        try:
            vals = [float(x) for x in raw_min.split(",")]
            if len(vals) == 3:
                min_y = vals[1]
        except ValueError:
            min_y = None
    he = sizes[engine.id][2]
    ht = sizes[tank.id][2]
    hp = sizes[pod.id][2]
    hc = sizes[chute.id][2]
    bottom_y = min_y if min_y is not None else engine.position[1] - he / 2.0
    y_engine = bottom_y + he / 2.0
    y_tank = bottom_y + he + ht / 2.0
    y_pod = bottom_y + he + ht + hp / 2.0
    y_chute = bottom_y + he + ht + hp + hc / 2.0
    y_crew = y_pod
    # JNO +Y up -> PCW z = -y; all benchmark parts are on the central axis.
    return {
        pod.id: (0.0, 0.0, _r9(-y_pod)),
        chute.id: (0.0, 0.0, _r9(-y_chute)),
        tank.id: (0.0, 0.0, _r9(-y_tank)),
        engine.id: (0.0, 0.0, _r9(-y_engine)),
        crew.id: (0.0, 0.0, _r9(-y_crew)),
    }


def _object_parts_override(def_id: str, dry: float, size: tuple[float, float, float], prop_capacity: float, engine_isp: float | None) -> dict[str, Any]:
    ov: dict[str, Any] = {
        "dry_mass": _r9(dry),
        "size": _vec3_json(size),
    }
    if def_id in {"capsule_mk2", "fuel_tank_medium"} or prop_capacity > 0.0:
        # Explicitly write the propellant capacity (even 0) so a source part without a JNO
        # <FuelTank> does not inherit the catalog archetype's default propellant load.
        ov["resources"] = {"propellant": {"capacity": _r9(max(0.0, prop_capacity))}}
    if def_id == "engine_chem_m2" and engine_isp is not None:
        ov["engine"] = {
            "thrust_vac": mapping.ENGINE_THRUST_VAC_N,
            "isp_vac": _r9(engine_isp),
        }
    return ov


def _craft_fingerprint(craft: dict[str, Any]) -> str:
    payload = {
        "name": craft.get("name"),
        "label": craft.get("label"),
        "entity_id": craft.get("entity_id"),
        "axes": craft.get("axes"),
        "units": craft.get("units"),
        "bounds_min": craft.get("bounds_min"),
        "bounds_max": craft.get("bounds_max"),
        "com": craft.get("com"),
        "contact_radius_m": craft.get("contact_radius_m"),
        "parts": craft.get("parts"),
        "stages": craft.get("stages"),
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


# --------------------------------------------------------------------------- compile
def compile_document(doc: JnoDocument) -> dict[str, Any]:
    warnings: list[str] = list(doc.warnings)
    ordered, by_id, uid_of, parent_src, parent_uid = _order_parts(doc, warnings)
    pid_order = [p.id for p in ordered]

    mappings: dict[int, mapping.PartMapping] = {pid: mapping.map_part(by_id[pid].part_type) for pid in pid_order}
    sizes: dict[int, tuple[float, float, float]] = {
        pid: tuple(_r9(v) for v in mapping.size_for_part(by_id[pid], mappings[pid])) for pid in pid_order
    }

    # Assign parts to source rigid bodies; build body-map for fuel-type defaults.
    body_of: dict[int, int] = {}
    body_parts: dict[int, list[int]] = {}
    for body in doc.bodies:
        pids: list[int] = []
        for pid in body.part_ids:
            if pid not in by_id:
                _add_warning(warnings, f"body_references_missing_part: Body {body.id} references unknown part id {pid}")
                continue
            if pid in body_of:
                _add_warning(warnings, f"part_in_multiple_bodies: part id {pid} appears in Body {body.id} after Body {body_of[pid]}; first kept")
                continue
            body_of[pid] = body.id
            pids.append(pid)
        body_parts[body.id] = pids
    for pid in pid_order:
        if pid not in body_of:
            _add_warning(warnings, f"part_without_body: part id {pid} not listed in any Body; treated as its own rigid body")

    # Fuel info per part. Default fuel type comes from an engine in the same body when present.
    fuel_by_pid: dict[int, dict[str, Any]] = {}
    for pid in pid_order:
        part = by_id[pid]
        default_ft = None
        bid = body_of.get(pid)
        candidates = body_parts.get(bid, []) if bid is not None else [pid]
        for other in candidates:
            ft = _engine_fuel_type(by_id[other])
            if ft:
                default_ft = ft
                break
        fuel_by_pid[pid] = _extract_fuel(part, default_ft)
        if fuel_by_pid[pid]["capacity_kg"] > 0.0 and not mappings[pid].supported:
            _add_warning(
                warnings,
                f"propellant_in_unsupported_part_dropped: part {pid} ({part.part_type}) carries propellant but maps to a passive placeholder",
            )

    # Dry masses by source rigid body.
    dry_by_pid: dict[int, float] = {}
    for body in doc.bodies:
        pids = body_parts.get(body.id, [])
        if not pids:
            continue
        dry_by_pid.update(
            _distribute_body_dry(
                pids,
                by_id,
                mappings,
                sizes,
                fuel_by_pid,
                body.mass,
                warnings,
                f"Body {body.id}",
            )
        )
    for pid in pid_order:
        if pid not in dry_by_pid:
            part = by_id[pid]
            exp = mapping.explicit_dry_mass_kg(part)
            dry_by_pid[pid] = exp if exp is not None else mapping.structural_weight_estimate(part, mappings[pid], sizes[pid])

    # Visual bounding-box centres.
    benchmark_layout = _is_benchmark_layout(ordered)
    if benchmark_layout:
        visual_pos = _benchmark_stack_positions(ordered, sizes, doc.root_attrs)
    else:
        visual_pos = {pid: tuple(_r9(v) for v in map_jno_position(by_id[pid].position)) for pid in pid_order}

    # Bounds from visual boxes.
    bounds_min = [math.inf, math.inf, math.inf]
    bounds_max = [-math.inf, -math.inf, -math.inf]
    for pid in pid_order:
        pos = visual_pos[pid]
        size = sizes[pid]
        for axis in range(3):
            bounds_min[axis] = min(bounds_min[axis], pos[axis] - size[axis] / 2.0)
            bounds_max[axis] = max(bounds_max[axis], pos[axis] + size[axis] / 2.0)
    bounds_min = [_r9(v) for v in bounds_min]
    bounds_max = [_r9(v) for v in bounds_max]

    # Mass properties: COM uses current wet (dry + fuel) masses.
    part_mass: dict[int, float] = {}
    total_mass = 0.0
    weighted = [0.0, 0.0, 0.0]
    for pid in pid_order:
        m = max(0.0, dry_by_pid[pid]) + fuel_by_pid[pid]["fuel_kg"]
        part_mass[pid] = m
        total_mass += m
        p = visual_pos[pid]
        for axis in range(3):
            weighted[axis] += p[axis] * m
    if total_mass > 0.0:
        com = [weighted[i] / total_mass for i in range(3)]
    else:
        com = [0.0, 0.0, 0.0]
    com = [_r9(v) for v in com]

    # Contact radius: distance along body +Z from COM to the lowest visual point.
    lowest_z = max(visual_pos[pid][2] + sizes[pid][2] / 2.0 for pid in pid_order)
    contact_radius = lowest_z - com[2]
    if not math.isfinite(contact_radius) or contact_radius < 0.01:
        contact_radius = max(0.01, (bounds_max[2] - bounds_min[2]) / 2.0)
    contact_radius = _r9(contact_radius)

    # Summary warnings (structured per contract).
    n_bodies = len(doc.bodies)
    if n_bodies > 1:
        _add_warning(
            warnings,
            f"multi_body_merged: {n_bodies} source rigid bodies merged into one PCW vessel "
            f"(bodies: {', '.join(str(b.id) for b in doc.bodies)})",
        )
    non_identity_rot = [p for p in ordered if not is_identity_rotation(p.rotation)]
    if non_identity_rot:
        _add_warning(
            warnings,
            f"part_rotation_not_simulated: {len(non_identity_rot)} part(s) carry non-identity rotations "
            "(preserved in craft.parts[].rot; current core placement model is translation-only)",
        )
    unsupported_counts: dict[str, int] = {}
    unsupported_reason: dict[str, str] = {}
    for p in ordered:
        mp = mappings[p.id]
        if not mp.supported:
            unsupported_counts[p.part_type] = unsupported_counts.get(p.part_type, 0) + 1
            unsupported_reason[p.part_type] = mp.reason or "unsupported"
    for ptype in sorted(unsupported_counts):
        _add_warning(
            warnings,
            f"unsupported_part_type: {ptype} x{unsupported_counts[ptype]} mapped to native placeholder "
            f"'truss' (passive mass+visual only; {unsupported_reason[ptype]})",
        )
    if any(mp.native_def == "parachute_canister" for mp in mappings.values()):
        _add_warning(
            warnings,
            "parachute_passive: parachute canister contributes mass and visual only; parachute deployment physics is not simulated",
        )
    if any(mp.native_def == "crew_member" for mp in mappings.values()):
        _add_warning(
            warnings,
            "crew_member_passive: crew members carry mass with render=false; no EVA/crew simulation",
        )
    if any(mp.native_def == "engine_chem_m2" for mp in mappings.values()):
        _add_warning(
            warnings,
            f"engine_performance_estimated: native engine_chem_m2 calibrated at {mapping.ENGINE_THRUST_VAC_N:.0f} N / "
            f"{mapping.ENGINE_ISP_VAC_S:.0f} s for benchmark TWR 1.2-1.5 (see docs/JNO_BRIDGE.md)",
        )

    # craft.parts in uid order.
    craft_parts: list[dict[str, Any]] = []
    for uid, pid in enumerate(pid_order):
        part = by_id[pid]
        mp = mappings[pid]
        size = sizes[pid]
        pos = visual_pos[pid]
        rot = rotation_to_quat_pcw(part.rotation)
        craft_parts.append(
            {
                "uid": uid,
                "def": mp.native_def,
                "name": mp.name,
                "category": mp.category,
                "role": mp.role,
                "stage": _int_or_none(part.attrs.get("activationStage")),
                "pos": [_r9(pos[0]), _r9(pos[1]), _r9(pos[2])],
                "rot": rot,
                "size": [_r9(size[0]), _r9(size[1]), _r9(size[2])],
                "fill": _r9(fuel_by_pid[pid]["fill"]),
                "render": mp.render,
                "crew": mp.crew,
                "parent": parent_uid[pid],
                "source_ref": {"part_id": str(pid), "part_type": part.part_type},
            }
        )

    # Stages grouped from activationStage values (uids after topological sorting).
    stage_groups: dict[int, list[int]] = {}
    for uid, cp in enumerate(craft_parts):
        if cp["stage"] is not None:
            stage_groups.setdefault(cp["stage"], []).append(uid)
    stages = [{"index": idx, "parts": stage_groups[idx]} for idx in sorted(stage_groups)]
    if stages:
        _add_warning(
            warnings,
            "staging_not_simulated: activation stages preserved in craft.stages for data/future use; current core does not simulate staging/decoupling",
        )

    # Scenario placements: same coordinates as visual manifest (COM matches), with overrides.
    scenario_parts: list[dict[str, Any]] = []
    for uid, pid in enumerate(pid_order):
        part = by_id[pid]
        mp = mappings[pid]
        engine_fuel_type = _engine_fuel_type(part)
        engine_isp = mapping.isp_for_fuel(engine_fuel_type, mapping.ENGINE_ISP_VAC_S) if mp.native_def == "engine_chem_m2" else None
        ov = _object_parts_override(
            mp.native_def,
            dry_by_pid[pid],
            sizes[pid],
            fuel_by_pid[pid]["capacity_kg"],
            engine_isp,
        )
        scenario_parts.append(
            {
                "def": mp.native_def,
                "pos": _vec3_json(visual_pos[pid]),
                "fill": _r9(fuel_by_pid[pid]["fill"]),
                "parent": parent_uid[pid],
                "overrides": ov,
            }
        )

    display_name = doc.name.strip() or doc.path.stem or "craft"
    scenario_name = (doc.path.stem.strip("_").lower() or "craft") + "_benchmark"
    entity_name = display_name
    contact_tag = f"{contact_radius:.9f}".rstrip("0").rstrip(".") or "0"
    scenario = {
        "name": scenario_name,
        "description": f"Compiled from imported craft '{doc.file_name}' via {ADAPTER_ID}; Earth launch pad, body +Z down.",
        "dt_core": DT_CORE_S,
        "root_name": "SSB",
        "root_mu": 0.0,
        "time_mode": "single_player",
        "initial_time_scale": 1.0,
        "min_time_scale": None,
        "per_tick_budget_us": None,
        "seed": 0,
        "rebase_threshold": 100000000.0,
        "history": {"enabled": False, "interval_ticks": 100, "max_frames": 64},
        "granted": [],
        "frames": [copy.deepcopy(Earth_FRAME)],
        "domains": copy.deepcopy(LAUNCH_DOMAINS),
        "entities": [
            {
                "name": entity_name,
                "kind": "vessel",
                "frame": "Earth",
                "pos": {"x": _r9(EARTH_RADIUS_M + contact_radius), "y": 0.0, "z": 0.0},
                "vel": {"x": 0.0, "y": 0.0, "z": 0.0},
                "attitude": dict(LAUNCH_ATTITUDE),
                "ang_vel": {"x": 0.0, "y": 0.0, "z": 0.0},
                "mass": None,
                "dry_mass": None,
                "inertia_diag": None,
                "resources": {},
                "parts": scenario_parts,
                "engine": None,
                "throttle": 0.0,
                "tags": {"contact_radius": contact_tag},
                "landed": False,
            }
        ],
        "commands": [],
    }

    source_meta = {
        "adapter": ADAPTER_ID,
        "source_file": doc.file_name,
        "xml_version": doc.xml_version,
        "root_attributes": dict(doc.root_attrs),
        "bodies": [
            {
                "id": b.id,
                "source_part_ids": list(b.part_ids),
                "uids": [uid_of[pid] for pid in b.part_ids if pid in uid_of],
                "mass_jno": b.mass,
                "mass_kg": (b.mass * mapping.JNO_MASS_UNIT_KG) if b.mass is not None else None,
                "merged": True,
            }
            for b in doc.bodies
        ],
        "merged_bodies": n_bodies,
        "connections": [
            {
                "partA": c.part_a,
                "partB": c.part_b,
                "uids": [uid_of.get(c.part_a), uid_of.get(c.part_b)],
                "attachPointsA": c.attrs.get("attachPointsA"),
                "attachPointsB": c.attrs.get("attachPointsB"),
            }
            for c in doc.connections
        ],
        "benchmark_layout": benchmark_layout,
        "raw_xml": doc.raw_xml,
    }

    craft = {
        "name": display_name,
        "label": display_name,
        "source": {
            "kind": "jno-xml",
            "adapter": ADAPTER_ID,
            "file": doc.file_name,
            "version": doc.xml_version,
        },
        "entity_id": 1,
        "axes": "pcw_body_z_down",
        "units": "m,kg,s",
        "bounds_min": bounds_min,
        "bounds_max": bounds_max,
        "com": com,
        "contact_radius_m": contact_radius,
        "parts": craft_parts,
        "stages": stages,
        "warnings": warnings,
        "source_meta": source_meta,
    }
    source_meta["import_fingerprint"] = _craft_fingerprint(craft)
    package = {
        "format": PCW_CRAFT_FORMAT,
        "craft": craft,
        "scenario": scenario,
    }
    errors = validate_package(package)
    if errors:
        raise PcwFormatError(f"{doc.path}: compiled package failed validation: " + "; ".join(errors[:5]))
    return package


def compile_jno_xml(xml_path: str | Path) -> dict[str, Any]:
    doc = parse_file(xml_path)
    return compile_document(doc)