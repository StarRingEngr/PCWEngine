"""Documented **mock core** for PCWEngine UI v4 tests and mock-only evidence.

This module is *not* a physics implementation and never runs in the real application unless
the user explicitly passes ``--mock`` / ``PCW_UI_V4_MOCK=1``.  It exists so the UI protocol
adapter, geometry handles, camera lock, planet view and event visuals can be tested against
the frozen v4 wire contract (``agent_docs/05_core_engine_v4.md`` §2) while the Rust core is
being finished.  Every number produced here is deterministic mock state and is labelled as
such in reports.
"""

from __future__ import annotations

import copy
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..design.craft_client import CraftServeError
from ..render import frames as fr
from ..render import plume_model


# ---------------------------------------------------------------------- catalog
def _node(node_id: str, kind: str, y: float, ny: float, radius: float) -> Dict[str, Any]:
    return {
        "id": node_id,
        "kind": kind,
        "local_position_m": [0.0, round(float(y), 5), 0.0],
        "normal": [0.0, float(ny), 0.0],
        "radius_m": round(float(radius), 5),
    }


def _catalog_part(
    def_id: str,
    name: str,
    kind: str,
    *,
    shape: Optional[Dict[str, Any]],
    nodes: List[Dict[str, Any]],
    props: List[Dict[str, Any]],
    color: str,
    mvp_visible: bool = True,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": def_id,
        "def": def_id,
        "name": name,
        "kind": kind,
        "mvp_visible": bool(mvp_visible),
        "color": color,
        "shape": shape,
        "attachment_nodes": nodes,
        "property_schema": props,
        "properties": props,
    }
    if extra:
        out.update(extra)
    return out


def _prop(key: str, label: str, group: str, ptype: str, unit: str, *, value: Any = None,
          editable: bool = True, submit: str = "set_property", affects: bool = True,
          vmin: Optional[float] = None, vmax: Optional[float] = None, step: Optional[float] = None) -> Dict[str, Any]:
    """v5 catalog property schema entry (agent_docs/09_core_v5_sync.md §4)."""
    out: Dict[str, Any] = {
        "key": key, "label": label, "group": group, "type": ptype, "kind": ptype,
        "unit": unit, "editable": bool(editable),
        "affects_physics": bool(affects), "submit": submit, "advanced": False,
    }
    if value is not None:
        out["value"] = value
    if vmin is not None:
        out["min"] = float(vmin)
    if vmax is not None:
        out["max"] = float(vmax)
    if step is not None:
        out["step"] = float(step)
    if not editable:
        out["submit"] = "read_only"
    return out


def mock_catalog() -> Dict[str, Any]:
    def geom_props(rmin: float, rmax: float, hmin: float, hmax: float) -> List[Dict[str, Any]]:
        return [
            _prop("r_top_m", "顶半径", "结构", "number", "m", vmin=rmin, vmax=rmax, step=0.05, submit="set_geometry"),
            _prop("r_bottom_m", "底半径", "结构", "number", "m", vmin=rmin, vmax=rmax, step=0.05, submit="set_geometry"),
            _prop("height_m", "高度", "结构", "number", "m", vmin=hmin, vmax=hmax, step=0.05, submit="set_geometry"),
        ]
    color_prop = _prop("color", "颜色", "外观", "color", "", value="#9BA7B4", affects=False, submit="set_property")
    ctrl_props = geom_props(0.15, 5.0, 0.30, 12.0) + [
        dict(color_prop, value="#9BA7B4"),
        _prop("dry_mass_kg", "干重", "派生", "number", "kg", value=0.0, editable=False, affects=True),
    ]
    tank_props = [
        _prop("fill", "加注比例", "推进", "number", "", value=1.0, vmin=0.0, vmax=1.0, step=0.05),
    ] + geom_props(0.2, 5.0, 0.4, 20.0) + [
        dict(color_prop, value="#7D8A96"),
        _prop("capacity_kg", "推进剂容量", "派生", "number", "kg", value=0.0, editable=False),
        _prop("dry_mass_kg", "干重", "派生", "number", "kg", value=0.0, editable=False),
        _prop("propellant_density_kg_m3", "推进剂密度", "派生", "number", "kg/m³", value=1015.0, editable=False),
    ]
    engine_props = [
        _prop("max_gimbal_deg", "最大摆角", "推进", "number", "°", value=8.0, vmin=0.0, vmax=15.0, step=0.5),
        _prop("nozzle_length_m", "喷管长度", "推进", "number", "m", value=0.78, vmin=0.30, vmax=2.00, step=0.02),
        _prop("gimbal_rate_deg_s", "摆角速率", "推进", "number", "°/s", value=25.0, vmin=1.0, vmax=60.0, step=1.0),
        _prop("min_throttle", "最小节流", "推进", "number", "", value=0.05, vmin=0.0, vmax=0.3, step=0.01),
        dict(color_prop, value="#8B6B4A"),
        _prop("nozzle_exit_radius_m", "喷口半径", "派生", "number", "m", value=0.34, editable=False),
        _prop("vacuum_thrust_n", "真空推力", "派生", "number", "N", value=190000.0, editable=False),
        _prop("vacuum_isp_s", "真空比冲", "派生", "number", "s", value=305.0, editable=False),
        _prop("base_height_m", "基座高度", "派生", "number", "m", value=0.42, editable=False),
        _prop("pivot_offset_m", "万向节偏置", "派生", "number", "m", value=0.42, editable=False),
        _prop("height_m", "总高", "派生", "number", "m", value=1.2, editable=False),
        _prop("dry_mass_kg", "干重", "派生", "number", "kg", value=0.0, editable=False),
    ]
    ctrl = _catalog_part(
        "ctrl_uncrewed", "无人控制舱", "controller",
        shape={"r_bottom_m": 1.0, "r_top_m": 1.0, "height_m": 2.9,
               "r_min_m": 0.15, "r_max_m": 5.0, "height_min_m": 0.30, "height_max_m": 12.0},
        nodes=[_node("top", "axial", 1.45, 1.0, 1.0), _node("bottom", "axial", -1.45, -1.0, 1.0)],
        props=ctrl_props, color="#9BA7B4",
    )
    tank = _catalog_part(
        "tank_steel_kerolox", "钢制煤油/液氧储罐", "tank",
        shape={"r_bottom_m": 1.0, "r_top_m": 1.0, "height_m": 3.5,
               "r_min_m": 0.2, "r_max_m": 5.0, "height_min_m": 0.4, "height_max_m": 20.0},
        nodes=[_node("top", "axial", 1.75, 1.0, 1.0), _node("bottom", "axial", -1.75, -1.0, 1.0)],
        props=tank_props, color="#7D8A96",
    )
    engine = _catalog_part(
        "engine_kerolox_liquid", "煤油/液氧液体发动机", "engine",
        shape={"r_bottom_m": 0.34, "r_top_m": 0.46, "height_m": 1.2,
               "r_min_m": 0.34, "r_max_m": 0.46, "height_min_m": 0.72, "height_max_m": 2.42, "editable": False},
        nodes=[], props=engine_props, color="#8B6B4A",
        extra={"base_height_m": 0.42, "pivot_offset_m": 0.42, "nozzle_exit_radius_m": 0.34,
               "nozzle_throat_radius_m": 0.12, "vacuum_thrust_n": 190000.0,
               "vacuum_isp_s": 305.0, "min_throttle": 0.05},
    )
    legacy = _catalog_part(
        "capsule_mk1", "旧版指令舱（遗留）", "controller",
        shape={"r_bottom_m": 0.6, "r_top_m": 0.6, "height_m": 1.9, "r_min_m": 0.2, "r_max_m": 2.0, "height_min_m": 0.5, "height_max_m": 4.0},
        nodes=[], props=[], color="#8A97A8", mvp_visible=False,
    )
    return {"parts": [ctrl, tank, engine, legacy]}

def part_schema(def_id: str) -> Optional[Dict[str, Any]]:
    for p in mock_catalog()["parts"]:
        if p["id"] == def_id:
            return p
    return None


# ---------------------------------------------------------------------- geometry / mass helpers
def _frustum_volume(rb: float, rt: float, h: float) -> float:
    return math.pi * h * (rb * rb + rb * rt + rt * rt) / 3.0


def _inner_radii(rb: float, rt: float, h: float) -> Tuple[float, float, float]:
    rmax = max(rb, rt)
    t_wall = max(0.002, 300000.0 * rmax / 120.0e6 * 0.5)
    t_cap = 1.5 * t_wall
    return max(0.0, rb - t_wall), max(0.0, rt - t_wall), max(0.0, h - 2.0 * t_cap)


def _mass_props(part: Dict[str, Any], catalog: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    cat = catalog or part_schema(str(part.get("def"))) or {}
    kind = str(part.get("kind") or cat.get("kind") or "")
    rb = float(part.get("r_bottom_m", 1.0))
    rt = float(part.get("r_top_m", 1.0))
    h = float(part.get("height_m", 1.0))
    props = part.get("properties") or {}
    if kind == "engine":
        cat = cat or {}
        base_h = float(cat.get("base_height_m", 0.42))
        L = float(props.get("nozzle_length_m", 0.78))
        re = float(cat.get("nozzle_exit_radius_m", 0.34))
        rt_th = float(cat.get("nozzle_throat_radius_m", 0.12))
        # mock core: mass grows with nozzle area/length; thrust/Isp change with expansion efficiency
        nozzle_vol = _frustum_volume(re, rt_th, L)
        dry = 55.0 + 0.10 * nozzle_vol * 7850.0
        alpha = math.atan2(max(0.0, re - rt_th), max(1e-3, L))
        eta_div = 0.5 * (1.0 + math.cos(alpha))
        thrust = float(cat.get("vacuum_thrust_n", 62000.0)) * eta_div
        isp = float(cat.get("vacuum_isp_s", 305.0)) * eta_div
        hp = 95.0
        return {
            "dry_mass_kg": dry, "propellant_mass_kg": 0.0, "propellant_capacity_kg": 0.0,
            "wet_mass_kg": dry, "hp": hp, "max_hp": hp, "thrust_n": thrust, "isp_s": isp,
        }
    vol = _frustum_volume(rb, rt, h)
    irmax = max(0.0, max(rb, rt) - max(0.002, 300000.0 * max(rb, rt) / 120.0e6 * 0.5))
    wall_t = max(0.002, 300000.0 * max(rb, rt) / 120.0e6 * 0.5)
    if kind == "controller":
        wall_t = max(0.002, wall_t)
        shell = _frustum_volume(rb, rt, h) - _frustum_volume(max(0.0, rb - wall_t), max(0.0, rt - wall_t), max(0.0, h - 3.0 * wall_t))
        dry = max(45.0, shell * 7850.0 * 1.10 + 45.0)
        hp = 160.0
        return {"dry_mass_kg": dry, "propellant_mass_kg": 0.0, "propellant_capacity_kg": 0.0, "wet_mass_kg": dry, "hp": hp, "max_hp": hp, "thrust_n": 0.0, "isp_s": 0.0}
    # tank
    rb_i, rt_i, h_i = _inner_radii(rb, rt, h)
    capacity = _frustum_volume(rb_i, rt_i, h_i) * 1015.0
    fill = max(0.0, min(1.0, float(props.get("fill", 1.0))))
    prop_mass = capacity * fill
    shell = vol - _frustum_volume(rb_i, rt_i, h_i)
    dry = max(10.0, shell * 7850.0 * 1.10)
    hp = max(45.0, 35.0 + 8.0 * h + 10.0 * max(rb, rt))
    return {
        "dry_mass_kg": dry, "propellant_mass_kg": prop_mass, "propellant_capacity_kg": capacity,
        "wet_mass_kg": dry + prop_mass, "hp": hp, "max_hp": hp, "thrust_n": 0.0, "isp_s": 0.0,
    }


def engine_geometry(part: Dict[str, Any], catalog: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cat = catalog or part_schema(str(part.get("def"))) or {}
    props = part.get("properties") or {}
    base_h = float(cat.get("base_height_m", 0.42))
    L = float(props.get("nozzle_length_m", 0.78))
    h = base_h + L
    re = float(cat.get("nozzle_exit_radius_m", 0.34))
    rt = float(cat.get("nozzle_throat_radius_m", 0.12))
    return {
        "base_height_m": base_h,
        "pivot_offset_m": base_h,
        "pivot_from_top_m": base_h,
        "nozzle_length_m": L,
        "nozzle_exit_radius_m": re,
        "nozzle_throat_radius_m": rt,
        "base_radius_m": float(cat.get("shape", {}).get("r_top_m", 0.46)) if isinstance(cat.get("shape"), dict) else 0.46,
        "height_m": h,
        "pivot_local_m": [0.0, h * 0.5 - base_h, 0.0],
        "exit_local_m": [0.0, -h * 0.5, 0.0],
    }


def _default_geometry(cat: Dict[str, Any]) -> Dict[str, float]:
    sh = cat.get("shape") or {}
    return {
        "r_bottom_m": float(sh.get("r_bottom_m", 1.0)),
        "r_top_m": float(sh.get("r_top_m", 1.0)),
        "height_m": float(sh.get("height_m", 1.0)),
    }


def _clamp_geometry(def_id: str, geom: Dict[str, Any], cat: Dict[str, Any]) -> Dict[str, float]:
    sh = cat.get("shape") or {}
    rb = float(geom.get("r_bottom_m", sh.get("r_bottom_m", 1.0)))
    rt = float(geom.get("r_top_m", sh.get("r_top_m", 1.0)))
    h = float(geom.get("height_m", sh.get("height_m", 1.0)))
    for val in (rb, rt, h):
        if not math.isfinite(val):
            raise CraftServeError("invalid_geometry", "几何参数不是有限数值")
    rmin = float(sh.get("r_min_m", 0.05))
    rmax = float(sh.get("r_max_m", 20.0))
    hmin = float(sh.get("height_min_m", 0.05))
    hmax = float(sh.get("height_max_m", 50.0))
    if rb < rmin - 1e-9 or rb > rmax + 1e-9 or rt < rmin - 1e-9 or rt > rmax + 1e-9 or h < hmin - 1e-9 or h > hmax + 1e-9:
        raise CraftServeError("invalid_geometry", f"几何超出范围：r∈[{rmin},{rmax}] h∈[{hmin},{hmax}]")
    return {"r_bottom_m": rb, "r_top_m": rt, "height_m": h}


def _properties_for(part: Dict[str, Any], cat: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for s in cat.get("property_schema") or []:
        key = str(s.get("key"))
        if key in (part.get("properties") or {}):
            out[key] = part["properties"][key]
        elif "value" in s:
            out[key] = s["value"]
    if cat.get("kind") == "engine":
        # expose geometry inputs from the catalog as the property defaults
        gg = engine_geometry({"def": cat["id"], "properties": out}, cat)
        part["geometry_inputs"] = gg
    return out


def _node_pos(part: Dict[str, Any], node: str) -> Tuple[float, float, float]:
    p = fr.vec_as_tuple(part.get("position_local_m"))
    h = float(part.get("height_m", 0.0))
    if node == "top":
        return (p[0], p[1] + h * 0.5, p[2])
    if node == "bottom":
        return (p[0], p[1] - h * 0.5, p[2])
    return p


def _conn_child_node(c: Dict[str, Any]) -> str:
    cn = c.get("child_node")
    if cn in ("top", "bottom"):
        return str(cn)
    return "top" if str(c.get("parent_node") or "bottom") == "bottom" else "bottom"


def node_occupancy_map(craft: Dict[str, Any]) -> Dict[int, Dict[str, bool]]:
    """Both endpoints of each connection occupy their node (parent node + child node)."""
    occ: Dict[int, Dict[str, bool]] = {}
    for p in craft.get("parts") or []:
        uid = int(p.get("uid", -1))
        occ.setdefault(uid, {"top": False, "bottom": False})
    for c in craft.get("connections") or []:
        pu = int(c.get("parent_uid", -1))
        pn = str(c.get("parent_node") or "")
        cu = int(c.get("child_uid", -1))
        cn = _conn_child_node(c)
        if pu in occ and pn in ("top", "bottom"):
            occ[pu][pn] = True
        if cu in occ and cn in ("top", "bottom"):
            occ[cu][cn] = True
    return occ


def primary_uid_of(craft: Dict[str, Any]) -> int:
    if craft.get("primary_uid") is not None:
        try:
            return int(craft["primary_uid"])
        except (TypeError, ValueError):
            pass
    if craft.get("root_uid") is not None:
        try:
            return int(craft["root_uid"])
        except (TypeError, ValueError):
            pass
    for p in craft.get("parts") or []:
        if p.get("kind") == "controller" or p.get("def") == "ctrl_uncrewed":
            return int(p.get("uid", 0))
    parts = craft.get("parts") or []
    return int(parts[0].get("uid", 0)) if parts else 0


def rebuild_layout(craft: Dict[str, Any]) -> None:
    """Recompute attached descendants while preserving every root/free-part position."""
    parts = craft.get("parts") or []
    by_uid = {int(p["uid"]): p for p in parts}
    children: Dict[int, List[Dict[str, Any]]] = {}
    incoming: set[int] = set()
    for c in craft.get("connections") or []:
        pu, cu = int(c.get("parent_uid", -1)), int(c.get("child_uid", -1))
        if pu in by_uid and cu in by_uid and pu != cu:
            children.setdefault(pu, []).append(c)
            incoming.add(cu)
    roots = [p for p in parts if int(p["uid"]) not in incoming]
    for root in roots:
        if not isinstance(root.get("position_local_m"), (list, tuple)) or len(root["position_local_m"]) != 3:
            root["position_local_m"] = [0.0, 0.0, 0.0]
        stack = [int(root["uid"])]
        seen: set[int] = set()
        while stack:
            uid = stack.pop()
            if uid in seen:
                continue
            seen.add(uid)
            par = by_uid.get(uid)
            if par is None:
                continue
            for c in children.get(uid, []):
                child = by_uid.get(int(c.get("child_uid")))
                if child is None:
                    continue
                node = str(c.get("parent_node") or "top")
                normal = (0.0, 1.0, 0.0) if node == "top" else (0.0, -1.0, 0.0)
                np = _node_pos(par, node)
                hc = float(child.get("height_m", 0.0))
                child["position_local_m"] = [np[0] + normal[0] * hc * 0.5, np[1] + normal[1] * hc * 0.5, np[2] + normal[2] * hc * 0.5]
                stack.append(int(child["uid"]))
    # canonical parent/parent_node/attach_node compatibility fields
    child_conn = {int(c.get("child_uid", -1)): c for c in craft.get("connections") or []}
    for part in parts:
        uid = int(part.get("uid", -1))
        c = child_conn.get(uid)
        if c is not None:
            part["parent"] = int(c.get("parent_uid"))
            part["parent_node"] = str(c.get("parent_node") or "top")
            part["attach_node"] = _conn_child_node(c)
        else:
            part["parent"] = None
            part["parent_node"] = None
            part["attach_node"] = None


def analyze_craft(craft: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return (analysis, validation) from a mock craft; all numbers are deterministic mock core."""
    parts = craft.get("parts") or []
    conns = craft.get("connections") or []
    primary_uid = primary_uid_of(craft)
    occ_map = node_occupancy_map(craft)
    warnings: List[str] = []
    warning_details: List[Dict[str, Any]] = []
    errors: List[str] = []
    by_uid = {int(p.get("uid", -999)): p for p in parts}
    for c in conns:
        par = by_uid.get(int(c.get("parent_uid", -2)))
        ch = by_uid.get(int(c.get("child_uid", -2)))
        if par is None or ch is None:
            errors.append("connection_missing_part")
            continue
        node = str(c.get("parent_node") or "top")
        child_node = _conn_child_node(c)
        pr = float(par.get("r_top_m" if node == "top" else "r_bottom_m", 1.0))
        cr = float(ch.get("r_top_m" if child_node == "top" else "r_bottom_m", 1.0))
        if abs(pr - cr) > 0.02:
            detail = {"parent_uid": int(par["uid"]), "parent_end": node,
                      "child_uid": int(ch["uid"]), "child_end": child_node,
                      "parent_radius_m": round(pr, 4), "child_radius_m": round(cr, 4),
                      "delta_m": round(pr - cr, 4)}
            warning_details.append(detail)
            warnings.append(f"interface_radius_mismatch:uid={int(par['uid'])}:{node}:delta={pr - cr:+.3f}")
    # connected components = assemblies
    adj: Dict[int, set[int]] = {int(p.get("uid", -1)): set() for p in parts}
    for c in conns:
        pu, cu = int(c.get("parent_uid", -1)), int(c.get("child_uid", -1))
        if pu in adj and cu in adj:
            adj[pu].add(cu); adj[cu].add(pu)
    comps: List[List[int]] = []
    seen: set[int] = set()
    for p in parts:
        uid = int(p.get("uid", -1))
        if uid in seen:
            continue
        comp: List[int] = []
        st = [uid]; seen.add(uid)
        while st:
            cur = st.pop(); comp.append(cur)
            for nb in adj.get(cur, ()):
                if nb not in seen:
                    seen.add(nb); st.append(nb)
        comps.append(sorted(comp))
    # stable order: primary first, then min part uid
    comps.sort(key=lambda cc: (0 if primary_uid in cc else 1, min(cc) if cc else 10**9))
    assembly_id_of: Dict[int, int] = {}
    for aid, cc in enumerate(comps):
        for u in cc:
            assembly_id_of[u] = aid
    out_parts: List[Dict[str, Any]] = []
    part_metrics: Dict[int, Dict[str, Any]] = {}
    for p in parts:
        uid = int(p.get("uid", -1))
        cat = part_schema(str(p.get("def"))) or {}
        kind = str(p.get("kind") or cat.get("kind") or "")
        mp = _mass_props(p, cat)
        pos = list(fr.vec_as_tuple(p.get("position_local_m")))
        props = copy.deepcopy(p.get("properties") or {})
        eg = engine_geometry(p, cat) if kind == "engine" else None
        # merge derived read-only fields for schema display/readback
        props["dry_mass_kg"] = round(float(mp["dry_mass_kg"]), 3)
        if kind == "tank":
            props["capacity_kg"] = round(float(mp["propellant_capacity_kg"]), 3)
            props["propellant_density_kg_m3"] = 1015.0
        if kind == "engine" and eg:
            props["nozzle_exit_radius_m"] = round(float(eg["nozzle_exit_radius_m"]), 5)
            props["vacuum_thrust_n"] = round(float(mp["thrust_n"]), 1)
            props["vacuum_isp_s"] = round(float(mp["isp_s"]), 2)
            props["base_height_m"] = round(float(eg["base_height_m"]), 4)
            props["pivot_offset_m"] = round(float(eg["pivot_offset_m"]), 4)
            props["height_m"] = round(float(eg["height_m"]), 4)
            props.setdefault("min_throttle", float(cat.get("min_throttle", 0.05)))
            props.setdefault("gimbal_rate_deg_s", 25.0)
        row: Dict[str, Any] = {
            "uid": uid, "def": str(p.get("def")), "id": str(p.get("def")),
            "name": str(cat.get("name") or p.get("name") or p.get("def")),
            "kind": kind, "role": kind, "mvp_visible": bool(cat.get("mvp_visible", True)),
            "position_local_m": [round(pos[0], 5), round(pos[1], 5), round(pos[2], 5)],
            "r_bottom_m": round(float(p.get("r_bottom_m", 1.0)), 5),
            "r_top_m": round(float(p.get("r_top_m", 1.0)), 5),
            "height_m": round(float(p.get("height_m", 1.0)), 5),
            "attach_parent": next((int(c.get("parent_uid")) for c in conns if int(c.get("child_uid", -1)) == uid), None),
            "attach_node": next((str(c.get("parent_node")) for c in conns if int(c.get("child_uid", -1)) == uid), ""),
            "dry_mass_kg": round(float(mp["dry_mass_kg"]), 3),
            "propellant_mass_kg": round(float(mp["propellant_mass_kg"]), 3),
            "propellant_capacity_kg": round(float(mp["propellant_capacity_kg"]), 3),
            "wet_mass_kg": round(float(mp["wet_mass_kg"]), 3),
            "total_mass_kg": round(float(mp["wet_mass_kg"]), 3),
            "hp": round(float(mp["hp"]), 1), "max_hp": round(float(mp["max_hp"]), 1),
            "destroyed": False,
            "color": str(p.get("color") or cat.get("color") or "#8A97A8"),
            "properties": props,
            "property_schema": copy.deepcopy(cat.get("property_schema") or []),
            "thrust_n": round(float(mp["thrust_n"]), 1), "isp_s": round(float(mp["isp_s"]), 2),
            "assembly_id": int(assembly_id_of.get(uid, 0)),
        }
        occ = occ_map.get(uid, {"top": False, "bottom": False})
        top_l = bool(occ.get("top")); bot_l = bool(occ.get("bottom"))
        row["node_occupancy"] = {"top": "occupied" if top_l else "free", "bottom": "occupied" if bot_l else "free"}
        row["node_occupied"] = {"top": top_l, "bottom": bot_l}
        row["geometry_locks"] = {"top": top_l, "bottom": bot_l, "height": bool(top_l and bot_l)}
        row["geometry_editability"] = {
            "r_top": True, "r_bottom": True, "mean_diameter": True,
            "extend_top": not top_l, "extend_bottom": not bot_l,
            "height": not (top_l and bot_l),
        }
        if kind == "engine" and eg:
            row["engine_geometry"] = eg
        out_parts.append(row)
        wt = float(mp["wet_mass_kg"])
        part_metrics[uid] = {"wet": wt, "dry": float(mp["dry_mass_kg"]),
                             "prop": float(mp["propellant_mass_kg"]),
                             "cap": float(mp["propellant_capacity_kg"]),
                             "thrust": float(mp["thrust_n"]), "isp": float(mp["isp_s"]),
                             "pos": pos}
    # assembly aggregates
    assemblies: List[Dict[str, Any]] = []
    for aid, cc in enumerate(comps):
        am = ad = ap = ac = ath = 0.0
        mx = my = mz = 0.0
        ai = 0.0
        for u in cc:
            m = part_metrics.get(u)
            if m is None:
                continue
            w = m["wet"]
            am += w; ad += m["dry"]; ap += m["prop"]; ac += m["cap"]; ath += m["thrust"]
            ai += m["thrust"] * m["isp"]
            mx += m["pos"][0] * w; my += m["pos"][1] * w; mz += m["pos"][2] * w
        com = [mx / am, my / am, mz / am] if am > 1e-9 else [0.0, 0.0, 0.0]
        has_ctrl = any((by_uid.get(u) or {}).get("kind") == "controller" or (by_uid.get(u) or {}).get("def") == "ctrl_uncrewed" for u in cc)
        is_primary = primary_uid in cc
        assemblies.append({
            "id": aid, "part_uids": list(cc), "part_count": len(cc),
            "primary": bool(is_primary), "has_controller": bool(has_ctrl),
            "controllable": bool(is_primary and has_ctrl),
            "mass_kg": round(am, 3), "dry_mass_kg": round(ad, 3),
            "propellant_mass_kg": round(ap, 3),
            "com_local_m": [round(com[0], 6), round(com[1], 6), round(com[2], 6)],
            "parts": list(cc),
            "thrust_n": round(ath, 1), "isp_s": round((ai / ath) if ath > 1e-9 else 0.0, 2),
            "delta_v_m_s": round(((ai / ath) * 9.80665 * math.log(max(1.0001, am / max(1e-3, ad)))) if ath > 1e-9 and ap > 0 else 0.0, 1),
        })
    primary_a = next((a for a in assemblies if a["primary"]), assemblies[0] if assemblies else None)
    total_mass = float(primary_a["mass_kg"]) if primary_a else 0.0
    total_dry = float(primary_a["dry_mass_kg"]) if primary_a else 0.0
    total_prop = float(primary_a["propellant_mass_kg"]) if primary_a else 0.0
    total_cap = float(primary_a.get("propellant_capacity_kg", total_prop)) if primary_a else 0.0
    pcom = list(primary_a["com_local_m"]) if primary_a else [0.0, 0.0, 0.0]
    p_uids = set(primary_a["part_uids"]) if primary_a else set()
    # recompute cap for primary because aggregate dict above omitted? include below
    total_cap = 0.0
    thrust_sum = 0.0; isp_w = 0.0
    for u in p_uids:
        m = part_metrics.get(u)
        if not m:
            continue
        total_cap += m["cap"]; thrust_sum += m["thrust"]; isp_w += m["thrust"] * m["isp"]
    if primary_a:
        primary_a["propellant_capacity_kg"] = round(total_cap, 3)
    isp = (isp_w / thrust_sum) if thrust_sum > 1e-9 else 0.0
    twr = (thrust_sum / (total_mass * 9.80665)) if total_mass > 1e-9 else 0.0
    mdot = (thrust_sum / (isp * 9.80665)) if isp > 1e-9 else 0.0
    dv = (isp * 9.80665 * math.log(max(1.0001, total_mass / max(1e-3, total_dry)))) if isp > 1e-9 and total_prop > 0 else 0.0
    stages = [{
        "stage": 1, "name": "第一级", "thrust_n": round(thrust_sum, 1), "isp_s": round(isp, 2),
        "twr": round(twr, 3), "delta_v_m_s": round(dv, 1), "mass_kg": round(total_mass, 1),
        "dry_mass_kg": round(total_dry, 1), "propellant_mass_kg": round(total_prop, 1),
    }]
    analysis: Dict[str, Any] = {
        "dry_mass_kg": round(total_dry, 3),
        "wet_mass_kg": round(total_mass, 3),
        "total_mass_kg": round(total_mass, 3),
        "propellant_mass_kg": round(total_prop, 3),
        "propellant_capacity_kg": round(total_cap, 3),
        "propellant_mass": round(total_prop, 3),
        "propellant_capacity": round(total_cap, 3),
        "com_local_m": pcom,
        "inertia_local_kg_m2": [[round(max(1.0, total_mass * 1.4), 2), 0.0, 0.0], [0.0, round(max(1.0, total_mass * 0.7), 2), 0.0], [0.0, 0.0, round(max(1.0, total_mass * 1.4), 2)]],
        "thrust_n": round(thrust_sum, 1), "isp_s": round(isp, 2), "twr": round(twr, 3),
        "delta_v_m_s": round(dv, 1), "mass_flow_kg_s": round(mdot, 3),
        "stages": stages, "parts": out_parts,
        "primary_uid": int(primary_uid), "assemblies": assemblies,
        "validation": {"errors": errors, "warnings": warnings, "warning_details": warning_details},
        "warnings": warnings, "warning_details": warning_details,
        "launch_site": {"ground_altitude_m": 0.0, "pad_top_altitude_m": 0.0, "earth_radius_m": 6371000.0},
        "core_mock": True,
    }
    return analysis, {"errors": errors, "warnings": warnings, "warning_details": warning_details, "interface_radius_mismatch": bool(warnings)}

def default_stage_plan(craft: Dict[str, Any]) -> List[Dict[str, Any]]:
    plan = craft.get("stage_plan")
    if isinstance(plan, list) and plan:
        return copy.deepcopy(plan)
    return [{"name": "第一级", "actions": [{"type": "ignite_engines", "label": "点火发动机", "parts": []}]}]


def default_craft(name: str = "MVP 演示载具") -> Dict[str, Any]:
    craft: Dict[str, Any] = {
        "format": "pcw.craft/1",
        "craft": {
            "name": name,
            "label": name,
            "source": "native",
            "root_uid": 0,
            "primary_uid": 0,
            "parts": [{
                "uid": 0, "def": "ctrl_uncrewed", "kind": "controller",
                "position_local_m": [0.0, 0.0, 0.0],
                "r_bottom_m": 1.0, "r_top_m": 1.0, "height_m": 2.9,
                "color": "#9BA7B4", "properties": {},
            }],
            "connections": [],
            "stages": [],
            "stage_plan": [{"name": "第一级", "actions": [{"type": "ignite_engines", "label": "点火发动机", "parts": []}]}],
            "warnings": [],
        },
        "scenario": {"name": "mvp-earth-pad", "dt_core": 0.05, "entities": [{"name": "craft"}]},
    }
    return craft


# ---------------------------------------------------------------------- mock craft-serve client
class MockCraftServeClient:
    """In-process JSON-object equivalent of ``pcw-headless craft-serve`` v4 (mock core)."""

    is_mock = True

    def __init__(self, cwd: Optional[str | Path] = None) -> None:
        self.cwd = Path(cwd) if cwd is not None else Path(".")
        self.ready = False
        self.reason = ""
        self.revision = 0
        self.craft: Optional[Dict[str, Any]] = None
        self.document: Optional[Dict[str, Any]] = None
        self.analysis: Optional[Dict[str, Any]] = None
        self.validation: Dict[str, Any] = {"errors": [], "warnings": []}
        self.can_undo = False
        self.can_redo = False
        self.active_path: Optional[str] = None
        self.saved_path: Optional[str] = None
        self.last_error: Optional[CraftServeError] = None
        self._undo: List[Dict[str, Any]] = []
        self._redo: List[Dict[str, Any]] = []

    def start(self, craft_path: Optional[str | Path] = None) -> bool:
        self.ready = True
        self.reason = ""
        if craft_path is not None:
            try:
                self.open_path(craft_path)
            except CraftServeError:
                self.ready = False
                self.reason = "mock 无法打开载具"
                return False
        return True

    def close(self) -> None:
        self.ready = False

    def _set_craft(self, doc: Dict[str, Any], *, revision: Optional[int] = None, snapshot_undo: Optional[Dict[str, Any]] = None, layout: bool = True) -> Dict[str, Any]:
        new_doc = copy.deepcopy(doc)
        craft = new_doc.get("craft") if isinstance(new_doc.get("craft"), dict) else new_doc
        new_doc = {"format": "pcw.craft/1", "craft": craft, "scenario": new_doc.get("scenario") or {"name": "mvp-earth-pad", "dt_core": 0.05, "entities": [{"name": "craft"}]}}
        if layout:
            rebuild_layout(craft)
        analysis, validation = analyze_craft(craft)
        if snapshot_undo is not None:
            self._undo.append(snapshot_undo)
            self._redo.clear()
        self.document = new_doc
        self.craft = copy.deepcopy(craft)
        self.analysis = analysis
        self.validation = validation
        self.revision = (self.revision + 1) if revision is None else int(revision)
        self.can_undo = bool(self._undo)
        self.can_redo = bool(self._redo)
        return {
            "ok": True,
            "revision": self.revision,
            "craft": copy.deepcopy(self.craft),
            "document": copy.deepcopy(self.document),
            "analysis": copy.deepcopy(self.analysis),
            "validation": copy.deepcopy(self.validation),
            "can_undo": self.can_undo,
            "can_redo": self.can_redo,
        }

    def _need(self) -> Dict[str, Any]:
        if not self.ready or self.document is None:
            raise CraftServeError("no_craft", "尚未新建设计或打开载具")
        assert self.document is not None
        return self.document

    def catalog(self) -> Dict[str, Any]:
        return {"ok": True, "catalog": mock_catalog()}

    def new(self, controller: str = "ctrl_uncrewed") -> Dict[str, Any]:
        if controller != "ctrl_uncrewed":
            raise CraftServeError("invalid_controller", f"mock 仅支持 ctrl_uncrewed，收到 {controller}")
        self._undo.clear()
        self._redo.clear()
        self.revision = 0
        self.active_path = None
        self.saved_path = None
        doc = default_craft()
        self.document = doc
        return self._set_craft(doc, revision=0)

    def open_path(self, path: str | Path) -> Dict[str, Any]:
        p = Path(path)
        if not p.is_absolute():
            p = (self.cwd / p).resolve()
        if not p.is_file():
            raise CraftServeError("io_error", f"文件不存在：{p}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            raise CraftServeError("invalid_json", str(exc)) from exc
        if not isinstance(data, dict) or not isinstance(data.get("craft"), dict):
            raise CraftServeError("invalid_craft", "缺少 craft 对象")
        self._undo.clear()
        self._redo.clear()
        self.revision = 0
        self.active_path = str(p)
        self.saved_path = str(p)
        self.document = data
        return self._set_craft(data, revision=0)

    def get_state(self) -> Dict[str, Any]:
        doc = self._need()
        return self._set_craft(doc, revision=self.revision, layout=False)

    def _commit(self, doc: Dict[str, Any], *, layout: bool = True) -> Dict[str, Any]:
        prev = copy.deepcopy(self.document or {})
        return self._set_craft(doc, snapshot_undo=prev, layout=layout)

    def _find(self, doc: Dict[str, Any], uid: int) -> Dict[str, Any]:
        for p in doc["craft"].get("parts") or []:
            if int(p.get("uid", -999)) == int(uid):
                return p
        raise CraftServeError("not_found", f"找不到零件 {uid}")

    def add_part(self, def_id: str, attach_to: Optional[Dict[str, Any]] = None, geometry: Optional[Dict[str, Any]] = None, property_overrides: Optional[Dict[str, Any]] = None, as_root: bool = False, position_local_m: Optional[List[float]] = None) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        craft = doc["craft"]
        cat = part_schema(def_id)
        if cat is None:
            raise CraftServeError("not_found", f"未知零件模板 {def_id}")
        parts = craft.setdefault("parts", [])
        geom = _default_geometry(cat)
        if geometry is not None:
            if cat.get("kind") == "engine":
                raise CraftServeError("not_parametric", "发动机不支持自由外形几何")
            geom = _clamp_geometry(def_id, {**geom, **geometry}, cat)
        if cat.get("kind") == "engine":
            props0 = {str(s["key"]): s.get("value") for s in cat.get("property_schema") or [] if s.get("editable")}
            L = float((property_overrides or {}).get("nozzle_length_m", props0.get("nozzle_length_m", 0.78)))
            geom = {"height_m": float(cat.get("base_height_m", 0.42)) + L,
                    "r_bottom_m": float(cat.get("nozzle_exit_radius_m", 0.34)),
                    "r_top_m": float((cat.get("shape") or {}).get("r_top_m", 0.46))}
        if not parts:
            if cat.get("kind") != "controller" and not as_root:
                raise CraftServeError("no_root", "空载具只能先放置控制舱根")
            uid = 0
            part = {"uid": uid, "def": def_id, "kind": cat.get("kind"), "position_local_m": [0.0, 0.0, 0.0],
                    "r_bottom_m": geom["r_bottom_m"], "r_top_m": geom["r_top_m"], "height_m": geom["height_m"],
                    "color": cat.get("color", "#8A97A8"), "properties": {}}
            for sd in cat.get("property_schema") or []:
                if "value" in sd and sd.get("key") not in ("dry_mass_kg", "capacity_kg", "height_m", "nozzle_exit_radius_m", "vacuum_thrust_n", "vacuum_isp_s", "base_height_m", "pivot_offset_m"):
                    part["properties"][str(sd["key"])] = sd["value"]
            craft["root_uid"] = 0
            craft["primary_uid"] = 0
            craft["parts"] = [part]
            self.document = doc
            return self._commit(doc)
        free_add = attach_to is None or not isinstance(attach_to, dict) or attach_to.get("uid") is None or not attach_to.get("node")
        if free_add:
            if position_local_m is None or not isinstance(position_local_m, (list, tuple)) or len(position_local_m) != 3:
                raise CraftServeError("invalid_request", "自由零件必须提供 position_local_m [x,y,z]")
            try:
                ppos = [float(position_local_m[0]), float(position_local_m[1]), float(position_local_m[2])]
            except (TypeError, ValueError):
                raise CraftServeError("invalid_request", "自由零件位置必须是数值")
            if not all(math.isfinite(v) for v in ppos):
                raise CraftServeError("invalid_request", "自由零件位置必须是有限数值")
            uid = max([int(p.get("uid", -1)) for p in parts] + [-1]) + 1
            part = {"uid": uid, "def": def_id, "kind": cat.get("kind"), "position_local_m": ppos,
                    "parent": None, "parent_node": None, "attach_node": None,
                    "r_bottom_m": geom["r_bottom_m"], "r_top_m": geom["r_top_m"], "height_m": geom["height_m"],
                    "color": cat.get("color", "#8A97A8"), "properties": {}}
            for sd in cat.get("property_schema") or []:
                key = str(sd.get("key"))
                if "value" in sd and sd.get("key") not in ("dry_mass_kg", "capacity_kg", "height_m", "nozzle_exit_radius_m", "vacuum_thrust_n", "vacuum_isp_s", "base_height_m", "pivot_offset_m"):
                    part["properties"][key] = sd["value"]
            if property_overrides:
                for k, v in property_overrides.items():
                    if any(str(sd.get("key")) == str(k) and sd.get("editable") for sd in cat.get("property_schema") or []):
                        part["properties"][str(k)] = v
            if cat.get("kind") == "engine":
                L = float(part["properties"].get("nozzle_length_m", 0.78))
                part["height_m"] = float(cat.get("base_height_m", 0.42)) + L
            parts.append(part)
            return self._commit(doc, layout=False)
        parent = self._find(doc, int(attach_to["uid"]))
        node = str(attach_to["node"])
        pcat = part_schema(str(parent.get("def"))) or {}
        node_ids = {str(n.get("id")) for n in pcat.get("attachment_nodes") or []}
        if node not in node_ids:
            raise CraftServeError("node_not_found", f"零件 {parent.get('uid')} 没有节点 {node}")
        if any(int(c.get("parent_uid", -1)) == int(parent["uid"]) and str(c.get("parent_node")) == node for c in craft.get("connections") or []):
            raise CraftServeError("node_occupied", f"节点 {node} 已被占用")
        uid = max([int(p.get("uid", -1)) for p in parts] + [-1]) + 1
        part = {"uid": uid, "def": def_id, "kind": cat.get("kind"), "position_local_m": [0.0, 0.0, 0.0],
                "r_bottom_m": geom["r_bottom_m"], "r_top_m": geom["r_top_m"], "height_m": geom["height_m"],
                "color": cat.get("color", "#8A97A8"), "properties": {}}
        for sd in cat.get("property_schema") or []:
            key = str(sd.get("key"))
            if "value" in sd and key not in ("dry_mass_kg", "capacity_kg", "nozzle_exit_radius_m", "vacuum_thrust_n", "vacuum_isp_s", "base_height_m", "pivot_offset_m"):
                part["properties"][key] = sd["value"]
        if property_overrides:
            for k, v in property_overrides.items():
                if any(str(sd.get("key")) == str(k) and sd.get("editable") for sd in cat.get("property_schema") or []):
                    part["properties"][str(k)] = v
        if cat.get("kind") == "engine":
            L = float(part["properties"].get("nozzle_length_m", 0.78))
            part["height_m"] = float(cat.get("base_height_m", 0.42)) + L
        parts.append(part)
        craft.setdefault("connections", []).append({
            "parent_uid": int(parent["uid"]), "parent_node": node,
            "child_uid": uid, "child_node": "top" if node == "bottom" else "bottom", "kind": "axial",
        })
        return self._commit(doc)

    def set_geometry(self, uid: int, r_bottom_m: Optional[float] = None, r_top_m: Optional[float] = None,
                     height_m: Optional[float] = None, extend_end: Optional[str] = None,
                     auto_resize: bool = False) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        craft = doc["craft"]
        part = self._find(doc, uid)
        cat = part_schema(str(part.get("def"))) or {}
        if str(part.get("kind")) == "engine" or cat.get("kind") == "engine":
            raise CraftServeError("not_parametric", "发动机几何由参数生成，不支持自由外形手柄")
        old = {k: float(part.get(k)) for k in ("r_bottom_m", "r_top_m", "height_m")}
        geom = dict(old)
        for k, v in (("r_bottom_m", r_bottom_m), ("r_top_m", r_top_m), ("height_m", height_m)):
            if v is not None:
                geom[k] = float(v)
        geom = _clamp_geometry(str(part.get("def")), geom, cat)
        ch_rb = abs(geom["r_bottom_m"] - old["r_bottom_m"]) > 1e-9
        ch_rt = abs(geom["r_top_m"] - old["r_top_m"]) > 1e-9
        ch_h = abs(geom["height_m"] - old["height_m"]) > 1e-9
        if not (ch_rb or ch_rt or ch_h):
            return self._set_craft(doc, revision=self.revision, layout=False)
        occ = node_occupancy_map(craft).get(int(uid), {"top": False, "bottom": False})
        top_l = bool(occ.get("top")); bot_l = bool(occ.get("bottom"))
        # v5: radius is always editable; occupancy only locks length/extend direction.
        if ch_h:
            if top_l and bot_l:
                raise CraftServeError("node_occupied", "两端均已连接，拆下任一端后可调整高度")
            if extend_end in ("top", "bottom"):
                if (extend_end == "top" and top_l) or (extend_end == "bottom" and bot_l):
                    raise CraftServeError("node_occupied", f"端 {extend_end} 已连接，不能向该端延伸；请拖动另一端")
                movable = extend_end
            elif top_l and not bot_l:
                movable = "bottom"
            elif bot_l and not top_l:
                movable = "top"
            else:
                # v5 contract (09): extend_end omitted -> keep bottom face fixed (extend top)
                movable = "top"
        # ---- auto_resize direct neighbours for changed radius ends
        conns = craft.get("connections") or []
        by_uid = {int(p["uid"]): p for p in craft.get("parts") or []}
        warnings_out: List[Dict[str, Any]] = []
        resized_uids: List[int] = []
        if ch_rt or ch_rb:
            ends: List[tuple[str, str, float]] = []
            if ch_rt:
                ends.append(("top", "r_top_m", geom["r_top_m"]))
            if ch_rb:
                ends.append(("bottom", "r_bottom_m", geom["r_bottom_m"]))
            for end, key, target in ends:
                neighbours: List[tuple[Dict[str, Any], str]] = []
                for c in conns:
                    if int(c.get("parent_uid", -1)) == int(uid) and str(c.get("parent_node")) == end:
                        chp = by_uid.get(int(c.get("child_uid", -1)))
                        if chp is not None:
                            cn = _conn_child_node(c)
                            neighbours.append((chp, "r_top_m" if cn == "top" else "r_bottom_m"))
                    if int(c.get("child_uid", -1)) == int(uid) and _conn_child_node(c) == end:
                        pap = by_uid.get(int(c.get("parent_uid", -1)))
                        if pap is not None:
                            pn = str(c.get("parent_node") or "top")
                            neighbours.append((pap, "r_top_m" if pn == "top" else "r_bottom_m"))
                for nb, nb_key in neighbours:
                    nb_cat = part_schema(str(nb.get("def"))) or {}
                    sh = nb_cat.get("shape") or {}
                    rmin = float(sh.get("r_min_m", 0.05)); rmax = float(sh.get("r_max_m", 20.0))
                    if auto_resize:
                        if target < rmin - 1e-9 or target > rmax + 1e-9:
                            raise CraftServeError("auto_resize_out_of_range", f"自动调整尺寸失败：相邻零件 {nb.get('uid')} 半径范围 [{rmin},{rmax}]，目标 {target:.3f}")
                        nb[nb_key] = target
                        if int(nb["uid"]) not in resized_uids:
                            resized_uids.append(int(nb["uid"]))
                    else:
                        old_nb = float(nb.get(nb_key, 1.0))
                        if abs(old_nb - target) > 0.02:
                            warnings_out.append({
                                "code": "interface_radius_mismatch", "uid": int(uid), "end": end,
                                "neighbour_uid": int(nb["uid"]), "delta_m": round(old_nb - target, 4),
                                "message": f"零件 {uid} {end} 与相邻零件 {nb['uid']} 半径不同（差 {old_nb - target:+.3f} m）",
                            })
        # ---- height anchor using extend_end / occupied end
        anchored_layout = False
        if ch_h:
            delta = geom["height_m"] - old["height_m"]
            old_pos = list(fr.vec_as_tuple(part.get("position_local_m")))
            if movable == "top":
                child_shift = +delta
                new_cy = old_pos[1] + 0.5 * delta
            else:
                child_shift = -delta
                new_cy = old_pos[1] - 0.5 * delta
            part.update(geom)
            part["position_local_m"] = [old_pos[0], new_cy, old_pos[2]]
            stack = [int(c.get("child_uid", -1)) for c in conns
                     if int(c.get("parent_uid", -1)) == int(uid) and str(c.get("parent_node")) == movable]
            seen = set()
            while stack:
                cu = int(stack.pop())
                if cu in seen or cu not in by_uid:
                    continue
                seen.add(cu)
                cp = by_uid[cu]
                cpos = fr.vec_as_tuple(cp.get("position_local_m"))
                cp["position_local_m"] = [cpos[0], cpos[1] + child_shift, cpos[2]]
                for c in conns:
                    if int(c.get("parent_uid", -1)) == cu:
                        stack.append(int(c.get("child_uid", -1)))
            anchored_layout = True
        else:
            part.update(geom)
        resp = self._commit(doc, layout=not anchored_layout)
        if resized_uids:
            resp["auto_resized_uids"] = resized_uids
        if warnings_out:
            resp["warnings"] = warnings_out
            resp["warning_details"] = warnings_out
        return resp

    def set_property(self, uid: int, property: str, value: Any) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        part = self._find(doc, uid)
        cat = part_schema(str(part.get("def"))) or {}
        schema = next((s for s in cat.get("property_schema") or [] if str(s.get("key")) == str(property)), None)
        if schema is None:
            raise CraftServeError("invalid_property", f"未知属性 {property}")
        if not schema.get("editable"):
            raise CraftServeError("property_not_editable", f"属性 {property} 不可编辑")
        ptype = str(schema.get("type") or schema.get("kind") or "")
        if ptype in ("float", "number", "int"):
            try:
                fv = float(value)
            except (TypeError, ValueError):
                raise CraftServeError("invalid_property", f"{property} 需要数值")
            lo = float(schema.get("min", -1e18)); hi = float(schema.get("max", 1e18))
            if not math.isfinite(fv) or fv < lo - 1e-9 or fv > hi + 1e-9:
                raise CraftServeError("invalid_property", f"{property} 超出范围 [{lo}, {hi}]")
            if ptype == "int":
                fv = int(round(fv))
            part.setdefault("properties", {})[str(property)] = fv
        elif ptype == "color":
            sv = str(value).strip()
            if not (len(sv) in (4, 7) and sv.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in sv[1:])):
                raise CraftServeError("invalid_property", f"{property} 需要 #RRGGBB 颜色")
            part.setdefault("properties", {})[str(property)] = sv
            part["color"] = sv
        else:
            part.setdefault("properties", {})[str(property)] = value
        if str(part.get("def")) == "engine_kerolox_liquid" and str(property) == "nozzle_length_m":
            L = float(part["properties"]["nozzle_length_m"])
            part["height_m"] = float(cat.get("base_height_m", 0.42)) + L
            part["r_bottom_m"] = float(cat.get("nozzle_exit_radius_m", 0.34))
            part["r_top_m"] = float((cat.get("shape") or {}).get("r_top_m", 0.46))
        return self._commit(doc)

    def move_part(self, uid: int, attach_to: Optional[Dict[str, Any]] = None, position_local_m: Optional[List[float]] = None) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        craft = doc["craft"]
        part = self._find(doc, uid)
        prim = primary_uid_of(craft)
        if int(uid) == prim:
            raise CraftServeError("cannot_move_root", "不能移动主指令舱根")
        if attach_to is None or not isinstance(attach_to, dict) or attach_to.get("uid") is None or not attach_to.get("node"):
            if position_local_m is None or not isinstance(position_local_m, (list, tuple)) or len(position_local_m) != 3:
                raise CraftServeError("invalid_request", "自由移动需要 position_local_m [x,y,z]")
            try:
                ppos = [float(position_local_m[0]), float(position_local_m[1]), float(position_local_m[2])]
            except (TypeError, ValueError):
                raise CraftServeError("invalid_request", "位置必须是数值")
            if not all(math.isfinite(v) for v in ppos):
                raise CraftServeError("invalid_request", "位置必须是有限数值")
            conns = craft.get("connections") or []
            old_pos = list(fr.vec_as_tuple(part.get("position_local_m")))
            d = [ppos[0] - old_pos[0], ppos[1] - old_pos[1], ppos[2] - old_pos[2]]
            craft["connections"] = [c for c in conns if int(c.get("child_uid", -1)) != int(uid)]
            part["parent"] = None; part["parent_node"] = None; part["attach_node"] = None
            # shift part + subtree rigidly by delta before layout (layout preserves root pos & relayouts children)
            by_uid = {int(p["uid"]): p for p in craft.get("parts") or []}
            stack = [int(uid)]; seen = set()
            while stack:
                cur = stack.pop()
                if cur in seen or cur not in by_uid:
                    continue
                seen.add(cur)
                cp = by_uid[cur]
                cpos = fr.vec_as_tuple(cp.get("position_local_m"))
                cp["position_local_m"] = [cpos[0] + d[0], cpos[1] + d[1], cpos[2] + d[2]]
                for c in craft.get("connections") or []:
                    if int(c.get("parent_uid", -1)) == cur:
                        stack.append(int(c.get("child_uid", -1)))
            return self._commit(doc)
        target_uid = int(attach_to["uid"])
        if target_uid == int(uid):
            raise CraftServeError("cycle", "不能接到自身")
        def descendants(u: int) -> set:
            out = {u}; changed = True
            while changed:
                changed = False
                for c in craft.get("connections") or []:
                    if int(c.get("parent_uid", -1)) in out and int(c.get("child_uid", -1)) not in out:
                        out.add(int(c.get("child_uid", -1))); changed = True
            return out
        if target_uid in descendants(int(uid)):
            raise CraftServeError("cycle", "不能移动到自身的子树中")
        target = self._find(doc, target_uid)
        node = str(attach_to["node"])
        tcat = part_schema(str(target.get("def"))) or {}
        if node not in {str(n.get("id")) for n in tcat.get("attachment_nodes") or []}:
            raise CraftServeError("node_not_found", f"目标没有节点 {node}")
        if any(int(c.get("parent_uid", -1)) == target_uid and str(c.get("parent_node")) == node and int(c.get("child_uid", -1)) != int(uid) for c in craft.get("connections") or []):
            raise CraftServeError("node_occupied", f"目标节点 {node} 已被占用")
        conns = craft.get("connections") or []
        conn = next((c for c in conns if int(c.get("child_uid", -1)) == int(uid)), None)
        if conn is None:
            conn = {"child_uid": int(uid), "child_node": "top", "kind": "axial"}
            craft.setdefault("connections", []).append(conn)
        conn["parent_uid"] = target_uid
        conn["parent_node"] = node
        conn["child_node"] = "top" if node == "bottom" else "bottom"
        return self._commit(doc)

    def detach_part(self, uid: int) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        craft = doc["craft"]
        part = self._find(doc, uid)
        prim = primary_uid_of(craft)
        if int(uid) == prim:
            raise CraftServeError("cannot_detach_root", "主指令舱不能断开为自由集合体")
        conns = craft.get("connections") or []
        had = any(int(c.get("child_uid", -1)) == int(uid) for c in conns)
        if had:
            craft["connections"] = [c for c in conns if int(c.get("child_uid", -1)) != int(uid)]
        part["parent"] = None; part["parent_node"] = None; part["attach_node"] = None
        if not had:
            return self._set_craft(doc, revision=self.revision, layout=False)
        return self._set_craft(doc, layout=False)

    def remove_part(self, uid: int, cascade: bool = False) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        craft = doc["craft"]
        part = self._find(doc, uid)
        prim = primary_uid_of(craft)
        if int(uid) == prim:
            raise CraftServeError("cannot_remove_root", "不能删除主指令舱")
        def descendants(u: int) -> List[int]:
            out: List[int] = []
            stack = [u]
            while stack:
                cur = stack.pop()
                for c in craft.get("connections") or []:
                    if int(c.get("parent_uid", -1)) == cur:
                        ch = int(c.get("child_uid", -1))
                        if ch not in out and ch != u:
                            out.append(ch); stack.append(ch)
            return out
        kids = descendants(int(uid))
        remove_set = {int(uid)} | (set(kids) if cascade else set())
        if not cascade:
            # direct children of the removed part become free assembly roots, preserving position
            direct = [int(c.get("child_uid", -1)) for c in craft.get("connections") or [] if int(c.get("parent_uid", -1)) == int(uid)]
            for cu in direct:
                chp = next((p for p in craft.get("parts") or [] if int(p.get("uid", -1)) == cu), None)
                if chp is not None:
                    chp["parent"] = None; chp["parent_node"] = None; chp["attach_node"] = None
        craft["parts"] = [p for p in craft.get("parts") or [] if int(p.get("uid", -1)) not in remove_set]
        craft["connections"] = [c for c in craft.get("connections") or [] if int(c.get("parent_uid", -1)) not in remove_set and int(c.get("child_uid", -1)) not in remove_set]
        # clean stage plans referencing removed uids
        for st in craft.get("stage_plan") or []:
            for a in st.get("actions") or []:
                if isinstance(a.get("parts"), list):
                    a["parts"] = [u for u in a["parts"] if int(u) not in remove_set]
        for st in craft.get("stages") or []:
            if isinstance(st, dict) and isinstance(st.get("parts"), list):
                st["parts"] = [u for u in st["parts"] if int(u) not in remove_set]
        return self._commit(doc, layout=False)

    def set_stage_plan(self, plan: List[Dict[str, Any]]) -> Dict[str, Any]:
        doc = copy.deepcopy(self._need())
        if not isinstance(plan, list) or not plan:
            raise CraftServeError("invalid_stage_plan", "stage_plan 不能为空")
        clean = []
        for s in plan:
            if not isinstance(s, dict):
                raise CraftServeError("invalid_stage_plan", "stage 必须为对象")
            acts = []
            for a in s.get("actions") or []:
                t = str(a.get("type") or "")
                if t not in ("ignite_engines", "shutdown_engines"):
                    raise CraftServeError("invalid_stage_plan", f"不支持的 stage 动作 {t}")
                acts.append({"type": t, "label": str(a.get("label") or ""), "parts": [int(x) for x in (a.get("parts") or [])]})
            clean.append({"name": str(s.get("name") or f"第 {len(clean) + 1} 级"), "actions": acts})
        doc["craft"]["stage_plan"] = clean
        return self._commit(doc)

    def undo(self) -> Dict[str, Any]:
        if not self._undo:
            raise CraftServeError("undo_empty", "没有可撤销的操作")
        self._redo.append(copy.deepcopy(self.document or {}))
        doc = self._undo.pop()
        return self._set_craft(doc)

    def redo(self) -> Dict[str, Any]:
        if not self._redo:
            raise CraftServeError("redo_empty", "没有可重做的操作")
        self._undo.append(copy.deepcopy(self.document or {}))
        doc = self._redo.pop()
        return self._set_craft(doc)

    def save_as(self, path: str | Path) -> Dict[str, Any]:
        doc = self._need()
        p = Path(path)
        if not p.is_absolute():
            p = (self.cwd / p).resolve()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise CraftServeError("io_error", str(exc)) from exc
        self.active_path = str(p)
        self.saved_path = str(p)
        return {"ok": True, "path": str(p), "revision": self.revision, "craft": copy.deepcopy(self.craft), "analysis": copy.deepcopy(self.analysis), "validation": copy.deepcopy(self.validation), "can_undo": self.can_undo, "can_redo": self.can_redo}

    def save(self, path: Optional[str | Path] = None) -> Dict[str, Any]:
        target = path or self.active_path
        if not target:
            raise CraftServeError("no_path", "未指定保存路径（请使用另存为）")
        return self.save_as(target)


# ---------------------------------------------------------------------- mock flight runtime
class MockFlightRuntime:
    """Deterministic deterministic mock *not-physics* runtime for UI v4 flight tests."""

    is_mock = True
    PAD_TOP_Y = 0.0  # v5 mock launch_site.pad_top_altitude_m (never 5.0)
    EARTH_RADIUS_M = 6371000.0
    LAUNCH_SITE = {"ground_altitude_m": 0.0, "pad_top_altitude_m": 0.0, "earth_radius_m": 6371000.0}

    def __init__(self, craft_doc: Dict[str, Any]) -> None:
        self.document = copy.deepcopy(craft_doc)
        self.craft = self.document.get("craft") if isinstance(self.document.get("craft"), dict) else self.document
        rebuild_layout(self.craft)
        self.analysis, self.validation = analyze_craft(self.craft)
        # runtime mutable state
        self.catalog = mock_catalog()
        self.t_s = 0.0
        self.throttle = 1.0
        self.stage_ignited = False
        self.stage_index = 1
        self._lifted = False
        self.stage_completed = False
        self.paused = False
        self.target_az = 0.0
        self.target_el = 90.0
        self.target_roll = 0.0
        self.att_az = 0.0
        self.att_el = 90.0
        self.att_roll = 0.0
        self.vx = 0.0
        self.vy = 0.0
        self.vz = 0.0
        self.altitude_m = 0.0
        self.com_world = [0.0, 0.0, 0.0]
        self.prop_state: Dict[int, float] = {}
        self.hp_state: Dict[int, float] = {int(p["uid"]): float(p.get("max_hp", p.get("hp", 100.0))) for p in self.analysis["parts"]}
        self.destroyed: set[int] = set()
        self.events: List[Dict[str, Any]] = []
        self._event_id = 0
        self.explosion_fired: set[int] = set()
        self.landed = False
        self.ground_contact_emitted = False
        self.gimbal_pitch = 0.0
        self.gimbal_yaw = 0.0
        self.gimbal_locked = False
        self.trajectory_unavailable = False
        self.trajectory: Dict[str, Any] = {}
        self._history: List[Dict[str, Any]] = []
        self._history_t = 0.0
        self._last_com = list(self.analysis.get("com_local_m") or [0.0, 0.0, 0.0])
        initial = self._compute_com_and_mass()
        self.com_world = [0.0, self.PAD_TOP_Y + float(initial[0][1]) - self._min_local_y(), 0.0]
        # v5: primary assembly vs free assemblies (lightweight independent bodies; no thrust/control)
        self.primary_uids = set()
        for a in self.analysis.get("assemblies") or []:
            if a.get("primary"):
                self.primary_uids = {int(u) for u in a.get("part_uids") or []}
                break
        if not self.primary_uids:
            self.primary_uids = {int(p["uid"]) for p in self.analysis.get("parts") or []}
        self.parts_by_uid = {int(p["uid"]): p for p in self.analysis.get("parts") or []}
        self.free_assemblies: List[Dict[str, Any]] = []
        for a in self.analysis.get("assemblies") or []:
            if a.get("primary"):
                continue
            uids = [int(u) for u in a.get("part_uids") or []]
            fcom = fr.vec_as_tuple(a.get("com_local_m"))
            pc = fr.vec_as_tuple(self.analysis.get("com_local_m"))
            pos = [self.com_world[0] + (fcom[0] - pc[0]),
                   self.com_world[1] + (fcom[1] - pc[1]),
                   self.com_world[2] + (fcom[2] - pc[2])]
            min_off = min((float(self.parts_by_uid[u].get("position_local_m", [0, 0, 0])[1]) - float(self.parts_by_uid[u].get("height_m", 0.0)) * 0.5 - fcom[1]) for u in uids if u in self.parts_by_uid) if uids else -0.5
            self.free_assemblies.append({
                "id": int(a.get("id", 0)), "primary": False,
                "part_uids": uids, "mass_kg": round(float(a.get("mass_kg", 0.0)), 3),
                "position_frame_m": [round(pos[0], 4), round(pos[1], 4), round(pos[2], 4)],
                "velocity_frame_m_s": [0.0, 0.0, 0.0], "attitude": [1.0, 0.0, 0.0, 0.0],
                "min_altitude_m": round(max(0.0, pos[1] + min_off - self.LAUNCH_SITE["ground_altitude_m"]), 3),
                "min_offset_m": min_off, "alive": True, "landed": False,
                "hp": {int(u): float(self.hp_state.get(int(u), 100.0)) for u in uids},
            })
        self.launch_site = dict(self.LAUNCH_SITE)
        self._push_history(force=True)
        self.trajectory = self._build_trajectory()

    def _min_local_y(self) -> float:
        return min((float(p.get("position_local_m", [0, 0, 0])[1]) - float(p.get("height_m", 0.0)) * 0.5 for p in self.analysis["parts"]), default=0.0)

    def _engine(self) -> Optional[Dict[str, Any]]:
        for p in self.analysis["parts"]:
            if p.get("kind") == "engine":
                return p
        return None

    def _tank(self) -> Optional[Dict[str, Any]]:
        for p in self.analysis["parts"]:
            if p.get("kind") == "tank":
                return p
        return None

    def _compute_com_and_mass(self) -> Tuple[List[float], float]:
        # incorporate runtime propellant fractions and destroyed parts (mock core only)
        mx = my = mz = 0.0
        total = 0.0
        all_mass = 0.0
        for p in self.analysis["parts"]:
            uid = int(p["uid"])
            if uid not in getattr(self, 'primary_uids', {uid}):
                continue
            mp = _mass_props(p)
            dry = float(mp["dry_mass_kg"])
            cap = float(mp["propellant_capacity_kg"])
            frac = self.prop_state.get(uid, 1.0)
            prop = max(0.0, cap * frac)
            mass = dry + prop
            if uid in self.destroyed:
                mass *= 0.25
            pos = fr.vec_as_tuple(p.get("position_local_m"))
            mx += pos[0] * mass
            my += pos[1] * mass
            mz += pos[2] * mass
            total += mass
            all_mass += mass
        if total <= 1e-9:
            return [0.0, 0.0, 0.0], 0.0
        return [mx / total, my / total, mz / total], total

    def _emit(self, kind: str, data: Dict[str, Any]) -> None:
        self._event_id += 1
        self.events.append({"id": self._event_id, "tick": int(round(self.t_s / 0.05)), "kind": kind, "data": data})

    def ignite_next_stage(self) -> None:
        if self.stage_completed:
            return
        if not self.stage_ignited:
            self.stage_ignited = True
            self._emit("StageActivated", {"stage": self.stage_index})
        self.stage_completed = True

    def set_gimbal(self, pitch_deg: float, yaw_deg: float, *, manual: bool = False) -> None:
        e = self._engine()
        if e is None:
            return
        maxg = float(e.get("properties", {}).get("max_gimbal_deg", 8.0))
        self.gimbal_pitch = max(-maxg, min(maxg, float(pitch_deg)))
        self.gimbal_yaw = max(-maxg, min(maxg, float(yaw_deg)))
        if manual:
            # Explicit test/evidence gimbal command: keep it until another manual command.
            self.gimbal_locked = True

    # ---- v4-flavoured command surface (mirrors EngineDriver so controllers share one path)
    def set_throttle(self, throttle: float) -> None:
        try:
            self.throttle = max(0.0, min(1.0, float(throttle)))
        except (TypeError, ValueError):
            pass

    def nudge_throttle(self, delta: float) -> float:
        self.set_throttle(self.throttle + float(delta))
        return self.throttle

    def queue_stage_activate(self) -> None:
        self.ignite_next_stage()

    def set_attitude_target(self, azimuth_deg: float, elevation_deg: float, roll_deg: Optional[float] = None) -> None:
        try:
            self.target_az = float(azimuth_deg) % 360.0
            self.target_el = max(-90.0, min(90.0, float(elevation_deg)))
            if roll_deg is not None:
                self.target_roll = float(roll_deg)
        except (TypeError, ValueError):
            pass

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)

    def toggle_pause(self) -> bool:
        self.paused = not self.paused
        return self.paused

    def request_reset(self) -> None:
        self.__init__(self.document)

    def query_trajectory(self, history_seconds: float = 600.0) -> Dict[str, Any]:
        if self.trajectory_unavailable:
            return {}
        self.trajectory = self._build_trajectory()
        return copy.deepcopy(self.trajectory)

    def query_sync(self, query: Dict[str, Any], timeout: float = 3.0) -> Optional[Dict[str, Any]]:
        q = str((query or {}).get("query") or "")
        if q == "trajectory":
            return self.query_trajectory(float((query or {}).get("history_seconds", 600.0)))
        if q in ("world", "launch_site", "site"):
            return {"launch_site": dict(self.LAUNCH_SITE), "earth_radius_m": self.EARTH_RADIUS_M}
        if q == "craft_analysis":
            return {"analysis": copy.deepcopy(self.analysis)}
        return None

    def mock_set_altitude(self, altitude_m: float) -> None:
        """Test hook (mock core only): place the mock craft at an altitude so the planet view
        has a meaningful trajectory; never used by the UI as a physics estimate."""
        self.altitude_m = max(0.0, float(altitude_m))
        self.com_world[1] = self.PAD_TOP_Y + self.altitude_m + max(0.0, float(self.analysis.get("com_local_m", [0, 0, 0])[1])) - self._min_local_y()
        self._history = []
        self._history_t = -999.0
        self._push_history(force=True)
        self.trajectory = self._build_trajectory()

    def mock_set_velocity(self, vx: float, vy: float, vz: float) -> None:
        self.vx, self.vy, self.vz = float(vx), float(vy), float(vz)
        self.trajectory = self._build_trajectory()

    def advance(self, dt: float) -> None:
        dt = max(0.0, float(dt))
        if self.paused or dt <= 0.0:
            return
        self.t_s += dt
        # chase target attitude (mock core control; deterministic)
        for cur_name, tgt_name, rate in (("att_az", "target_az", 26.0), ("att_el", "target_el", 32.0), ("att_roll", "target_roll", 55.0)):
            cur = float(getattr(self, cur_name))
            tgt = float(getattr(self, tgt_name))
            diff = tgt - cur
            step = max(-rate * dt, min(rate * dt, diff))
            setattr(self, cur_name, cur + step)
        # natural gimbal from attitude error (visual/control illustration; tests can override)
        if not getattr(self, "gimbal_locked", False):
            err_el = self.target_el - self.att_el
            err_az = self.target_az - self.att_az
            self.set_gimbal(err_el * 0.35, err_az * 0.12)
        # burn propellant
        engine = self._engine()
        thrust = 0.0
        active = False
        prop_kind = "kerolox"
        if engine is not None:
            uid = int(engine["uid"])
            mp = _mass_props(engine)
            max_g = float(engine.get("properties", {}).get("max_gimbal_deg", 8.0))
            L = float(engine.get("properties", {}).get("nozzle_length_m", 0.78))
            cat = part_schema("engine_kerolox_liquid") or {}
            re = float(cat.get("nozzle_exit_radius_m", 0.34))
            rt = float(cat.get("nozzle_throat_radius_m", 0.12))
            alpha = math.atan2(max(0.0, re - rt), max(1e-3, L))
            eta = 0.5 * (1.0 + math.cos(alpha))
            base_thrust = float(mp["thrust_n"]) * (float(engine.get("properties", {}).get("max_gimbal_deg", 8.0)) >= 0.0)
            tank = self._tank()
            tank_has_fuel = tank is not None and self.prop_state.get(int(tank["uid"]), 1.0) > 1e-4
            alive = uid not in self.destroyed and self.hp_state.get(uid, 1.0) > 0.0
            active = bool(self.stage_ignited and alive and tank_has_fuel)
            if active:
                thrust = base_thrust * self.throttle
                if self.throttle > 1e-4 and tank is not None:
                    # burn 2.5% capacity per simulated second (mock only)
                    tuid = int(tank["uid"])
                    frac = self.prop_state.get(tuid, 1.0)
                    frac = max(0.0, frac - 0.025 * dt * self.throttle)
                    self.prop_state[tuid] = frac
        mass = float(self._compute_com_and_mass()[1])
        # mock kinematics: thrust along nose direction; gravity -Y.
        # While unpowered on the launch pad the hold-down clamp keeps the craft fixed (no
        # spurious gravity drop / micro-impact before ignition).
        nose = fr.dir_from_az_el(self.att_az, self.att_el)
        a = thrust / max(1.0, mass)
        on_pad_hold = (thrust <= 0.0 and not self._lifted
                       and abs(self.vx) + abs(self.vy) + abs(self.vz) < 1e-6)
        if on_pad_hold:
            self.vx = self.vy = self.vz = 0.0
        else:
            self.vx += nose[0] * a * dt
            self.vy += nose[1] * a * dt - 9.80665 * dt
            self.vz += nose[2] * a * dt
            self.com_world[0] += self.vx * dt
            self.com_world[1] += self.vy * dt
            self.com_world[2] += self.vz * dt
            if self.vy > 0.4 or self.altitude_m > 1.0:
                self._lifted = True
        self.altitude_m = max(0.0, self.com_world[1] - self.PAD_TOP_Y)
        # ground contact when rocket bottom reaches pad/ground level
        com, _ = self._compute_com_and_mass()
        bottom_world = self.com_world[1] + (self._min_local_y() - float(com[1]))
        pad_y = self.PAD_TOP_Y + 300.0 * 0.0  # launched from pad; ground is y=0; visual pad top at 5m
        ground_level = 0.0
        # If we have left the launch pad area (altitude > 1m), crash against ground y=0 is
        # represented by pad top for short mock missions; keep a single contact plane at PAD_TOP_Y.
        if (not on_pad_hold) and (self._lifted or self.com_world[1] > self.PAD_TOP_Y + 0.3 or self.t_s > 0.1):
            # contact when bottom <= PAD_TOP_Y and descending (or after lift-off)
            if bottom_world <= self.PAD_TOP_Y + 1e-3 and self.vy <= 0.0 and not self.landed:
                self._handle_ground_impact(abs(self.vy))
        # v5: free assemblies fall independently under gravity, take ground damage; never affect primary mass/control
        self._advance_free_assemblies(dt)
        # update history/trajectory
        self._push_history(force=False)
        self.trajectory = self._build_trajectory()

    def _advance_free_assemblies(self, dt: float) -> None:
        g = 9.80665
        pad_top = float(self.LAUNCH_SITE.get("pad_top_altitude_m", 0.0))
        for a in self.free_assemblies:
            if not a.get("alive") or a.get("landed"):
                continue
            v = a["velocity_frame_m_s"]
            v[1] = float(v[1]) - g * dt
            pos = a["position_frame_m"]
            pos[0] = float(pos[0]) + float(v[0]) * dt
            pos[1] = float(pos[1]) + float(v[1]) * dt
            pos[2] = float(pos[2]) + float(v[2]) * dt
            alt = float(pos[1]) + float(a.get("min_offset_m", -0.5)) - pad_top
            a["min_altitude_m"] = round(max(0.0, alt), 3)
            if alt <= 0.0 and float(v[1]) <= 0.0:
                speed = abs(float(v[1]))
                uids = list(a.get("part_uids") or [])
                a["landed"] = True
                a["position_frame_m"][1] = round(pad_top - float(a.get("min_offset_m", -0.5)), 4)
                v[0] *= 0.2; v[1] = 0.0; v[2] *= 0.2
                self._emit("GroundContact", {"assembly_id": a["id"], "part_uids": uids, "normal_impact_speed_m_s": round(speed, 3), "free_assembly": True})
                self._emit("GroundImpact", {"assembly_id": a["id"], "part_uids": uids, "normal_impact_speed_m_s": round(speed, 3), "impact_speed_m_s": round(speed, 3), "free_assembly": True})
                any_alive = False
                for u in uids:
                    p = self.parts_by_uid.get(int(u))
                    if p is None:
                        continue
                    max_hp = float(self.hp_state.get(int(u), p.get("max_hp", 100.0)))
                    dmg = max(18.0, speed * (6.0 if p.get("kind") == "tank" else 3.5))
                    hp = max(0.0, max_hp - dmg)
                    self.hp_state[int(u)] = hp
                    self._emit("PartDamaged", {"uid": int(u), "assembly_id": a["id"], "def": p.get("def"), "hp": round(hp, 1), "max_hp": max_hp, "damage": round(dmg, 1), "cause": "free_assembly_ground_impact"})
                    if hp <= 0.0:
                        a["alive"] = False
                        self.destroyed.add(int(u))
                        self._emit("PartDestroyed", {"uid": int(u), "assembly_id": a["id"], "def": p.get("def"), "cause": "free_assembly_ground_impact"})
                        if p.get("kind") == "tank" and int(u) not in self.explosion_fired:
                            self.explosion_fired.add(int(u))
                            self._emit("Explosion", {"uid": int(u), "assembly_id": a["id"], "def": p.get("def"), "position_frame_m": list(a["position_frame_m"]), "radius_m": 4.0, "free_assembly": True})
                    else:
                        any_alive = True
                if not any_alive:
                    a["alive"] = False
                self._emit("Landed", {"assembly_id": a["id"], "free_assembly": True, "crashed": speed > 8.0, "speed_m_s": round(speed, 2)})

    def _handle_ground_impact(self, speed: float) -> None:
        self.landed = True
        com, mass = self._compute_com_and_mass()
        points = []
        for p in self.analysis["parts"]:
            uid = int(p["uid"])
            if uid in self.destroyed:
                continue
            pos = fr.vec_as_tuple(p.get("position_local_m"))
            low = (pos[0], pos[1] - float(p.get("height_m", 0.0)) * 0.5, pos[2])
            points.append({"part_uid": uid, "position_local_m": [round(low[0], 4), round(low[1], 4), round(low[2], 4)], "normal_impulse_n_s": round(max(1.0, speed * mass * 0.4), 2)})
        self._emit("GroundContact", {"points": points, "normal_impact_speed_m_s": round(speed, 3)})
        self._emit("GroundImpact", {"points": points, "normal_impact_speed_m_s": round(speed, 3), "impact_speed_m_s": round(speed, 3), "destroyed": speed > 10.0})
        self.vy = 0.0
        self.vx *= 0.2
        self.vz *= 0.2
        if speed > 4.0:
            # Damage parts from bottom up; tank explodes once when HP reaches 0 with propellant.
            for p in sorted(self.analysis["parts"], key=lambda x: -float(x.get("position_local_m", [0, 0, 0])[1])):
                uid = int(p["uid"])
                if uid in self.destroyed:
                    continue
                if p.get("kind") == "controller" and speed < 15.0:
                    dmg = min(40.0, speed * 2.0)
                elif p.get("kind") == "tank":
                    dmg = max(60.0, speed * 16.0)
                else:
                    dmg = max(15.0, speed * 4.0)
                max_hp = float(self.hp_state.get(uid, p.get("max_hp", 100.0)))
                new_hp = max(0.0, max_hp - dmg)
                self.hp_state[uid] = new_hp
                self._emit("PartDamaged", {"uid": uid, "def": p.get("def"), "hp": round(new_hp, 1), "max_hp": max_hp, "damage": round(dmg, 1), "cause": "ground_impact"})
                if new_hp <= 0.0:
                    self._destroy_part(p, "ground_impact")
        self._emit("Landed", {"tilt_deg": round(abs(90.0 - self.att_el), 1), "speed_m_s": round(speed, 2), "crashed": speed > 10.0})

    def _destroy_part(self, p: Dict[str, Any], cause: str) -> None:
        uid = int(p["uid"])
        if uid in self.destroyed:
            return
        self.destroyed.add(uid)
        pos = fr.vec_as_tuple(p.get("position_local_m"))
        self._emit("PartDestroyed", {"uid": uid, "def": p.get("def"), "cause": cause, "position_local_m": [pos[0], pos[1], pos[2]]})
        if p.get("kind") == "tank" and uid not in self.explosion_fired:
            frac = self.prop_state.get(uid, 1.0)
            mp = _mass_props(p)
            prop_mass = float(mp["propellant_capacity_kg"]) * frac
            if prop_mass > 1.0:
                self.explosion_fired.add(uid)
                energy = prop_mass * 2.5e6
                radius = max(3.0, (energy / 1.0e7) ** 0.5 * 2.0)
                self._emit("Explosion", {
                    "uid": uid, "def": p.get("def"), "position_local_m": [pos[0], pos[1], pos[2]],
                    "radius_m": round(radius, 2), "propellant_mass_kg": round(prop_mass, 2),
                    "energy_j": round(energy, 1), "blast_impulse_n_s": round(prop_mass * 180.0, 1),
                })
                # secondary damage to nearby parts
                for q in self.analysis["parts"]:
                    quid = int(q["uid"])
                    if quid == uid or quid in self.destroyed:
                        continue
                    qp = fr.vec_as_tuple(q.get("position_local_m"))
                    dist = max(0.3, fr.vec_len(fr.vec_sub(qp, pos)))
                    if dist <= radius * 2.5:
                        dmg = max(20.0, 120.0 / dist)
                        hp = max(0.0, self.hp_state.get(quid, 100.0) - dmg)
                        self.hp_state[quid] = hp
                        self._emit("PartDamaged", {"uid": quid, "def": q.get("def"), "hp": round(hp, 1), "max_hp": float(q.get("max_hp", 100.0)), "damage": round(dmg, 1), "cause": "explosion"})
                        if hp <= 0.0:
                            self._destroy_part(q, "explosion")

    def mock_force_descent(self, speed: float = 22.0, altitude_m: float = 12.0) -> None:
        """Test hook for the mock core to reach ground-impact evidence quickly."""
        self.vy = -abs(float(speed))
        self.com_world[1] = self.PAD_TOP_Y + self._min_local_y() * -1.0 + float(altitude_m)
        # simpler: place COM enough above pad for bottom at altitude_m
        com, _ = self._compute_com_and_mass()
        bottom_offset = self._min_local_y() - float(com[1])
        self.com_world[1] = self.PAD_TOP_Y + float(altitude_m) - bottom_offset
        self.landed = False
        self._lifted = True
        self.altitude_m = max(0.0, self.com_world[1] - self.PAD_TOP_Y)

    # ------------------------------------------------------------------ derived payload
    def _engine_entry(self, p: Dict[str, Any], active: bool, throttle: float, thrust: float, mass_flow: float) -> Dict[str, Any]:
        eg = p.get("engine_geometry") or {}
        cat = part_schema("engine_kerolox_liquid") or {}
        L = float(eg.get("nozzle_length_m", 0.78))
        re = float(eg.get("nozzle_exit_radius_m", 0.34))
        rt = float(eg.get("nozzle_throat_radius_m", 0.12))
        alpha = math.atan2(max(0.0, re - rt), max(1e-3, L))
        eta = 0.5 * (1.0 + math.cos(alpha))
        isp = float(cat.get("vacuum_isp_s", 305.0)) * eta
        p_c = 6.0e6 if active else 101325.0 * 0.0
        p_e = max(500.0, p_c * (rt / max(re, 1e-4)) ** 2 * 0.35) if active else 101325.0
        p_a = 101325.0 * math.exp(-max(0.0, float(getattr(self, 'altitude_m', 0.0))) / 8500.0)
        pos = fr.vec_as_tuple(p.get("position_local_m"))
        pivot_local = fr.vec_as_tuple(eg.get("pivot_local_m"))
        pivot_world = (pos[0] + pivot_local[0], pos[1] + pivot_local[1], pos[2] + pivot_local[2])
        qg = fr.engine_gimbal_quat(self.gimbal_pitch, self.gimbal_yaw)
        exhaust = fr.quat_rotate((0.0, -1.0, 0.0), qg)
        exit_offset = fr.quat_rotate((0.0, -L, 0.0), qg)
        exit_local = (pivot_world[0] + exit_offset[0], pivot_world[1] + exit_offset[1], pivot_world[2] + exit_offset[2])
        maxg = float(p.get("properties", {}).get("max_gimbal_deg", 8.0))
        mag = math.hypot(self.gimbal_pitch, self.gimbal_yaw)
        return {
            "uid": int(p["uid"]),
            "active": bool(active),
            "throttle": round(float(throttle), 4),
            "thrust_n": round(float(thrust), 2),
            "mass_flow_kg_s": round(float(mass_flow), 4),
            "chamber_pressure_pa": round(p_c, 1),
            "exit_pressure_pa": round(p_e, 1),
            "ambient_pressure_pa": round(p_a, 1),
            "area_ratio": round((re / max(rt, 1e-4)) ** 2, 3),
            "exit_radius_m": round(re, 4),
            "exit_velocity_m_s": round(isp * 9.80665, 2),
            "design_altitude_m": 5000.0,
            "propellant_kind": "kerolox",
            "gimbal_pitch_deg": round(self.gimbal_pitch, 4),
            "gimbal_yaw_deg": round(self.gimbal_yaw, 4),
            "gimbal_saturated": bool(mag > maxg + 0.05),
            "gimbal_pivot_local_m": [round(pivot_world[0], 5), round(pivot_world[1], 5), round(pivot_world[2], 5)],
            "nozzle_exit_local_m": [round(exit_local[0], 5), round(exit_local[1], 5), round(exit_local[2], 5)],
            "thrust_dir_local": [round(-exhaust[0], 6), round(-exhaust[1], 6), round(-exhaust[2], 6)],
            "exhaust_dir_local": [round(exhaust[0], 6), round(exhaust[1], 6), round(exhaust[2], 6)],
        }

    def derived(self) -> Dict[str, Any]:
        com, mass = self._compute_com_and_mass()
        engine_part = self._engine()
        active = False
        throttle = float(self.throttle)
        thrust = 0.0
        mdot = 0.0
        if engine_part is not None:
            uid = int(engine_part["uid"])
            tank = self._tank()
            has_fuel = tank is None or self.prop_state.get(int(tank["uid"]), 1.0) > 1e-4
            alive = (uid not in self.destroyed) and (self.hp_state.get(uid, 1.0) > 0.0)
            active = bool(self.stage_ignited and alive and has_fuel)
            if active:
                mp = _mass_props(engine_part)
                thrust = float(mp["thrust_n"]) * throttle
                mdot = float(self.analysis.get("mass_flow_kg_s", 0.0)) * throttle
        engines = []
        if engine_part is not None:
            engines.append(self._engine_entry(engine_part, active, throttle, thrust, mdot))
        parts_state = []
        for p in self.analysis["parts"]:
            uid = int(p["uid"])
            hp = float(self.hp_state.get(uid, p.get("max_hp", 100.0)))
            max_hp = float(self.hp_state.get(uid, p.get("max_hp", 100.0))) if False else float(p.get("max_hp", 100.0))
            parts_state.append({"uid": uid, "hp": round(hp, 1), "max_hp": round(max_hp, 1), "destroyed": uid in self.destroyed, "alive": uid not in self.destroyed})
        ctrl_alive = any(int(p["uid"]) not in self.destroyed for p in self.analysis["parts"] if p.get("kind") == "controller")
        ctrl_uids = [int(p["uid"]) for p in self.analysis["parts"] if p.get("kind") == "controller" and int(p["uid"]) not in self.destroyed]
        all_ctrl = [int(p["uid"]) for p in self.analysis["parts"] if p.get("kind") == "controller"]
        conns_out = []
        for c in self.craft.get("connections") or []:
            pu, cu = int(c.get("parent_uid", -1)), int(c.get("child_uid", -1))
            alive_e = pu not in self.destroyed and cu not in self.destroyed
            conns_out.append({
                "edge_id": f"{pu}.{c.get('parent_node', '')}->{cu}.{c.get('child_node', '')}",
                "parent_uid": pu, "parent_node": str(c.get("parent_node", "")),
                "child_uid": cu, "child_node": str(c.get("child_node", "")),
                "alive": bool(alive_e), "reason_broken": None if alive_e else "part_destroyed",
            })
        q_att = fr.quat_from_az_el_roll(self.att_az, self.att_el, self.att_roll)
        speed = math.sqrt(self.vx * self.vx + self.vy * self.vy + self.vz * self.vz)
        return {
            "coordinate_time_s": round(self.t_s, 4),
            "position_frame_m": [round(v, 5) for v in self.com_world],
            "velocity_frame_m_s": [round(self.vx, 4), round(self.vy, 4), round(self.vz, 4)],
            "attitude": [round(q_att[0], 6), round(q_att[1], 6), round(q_att[2], 6), round(q_att[3], 6)],
            "attitude_target": {"azimuth_deg": round(self.target_az, 3), "elevation_deg": round(self.target_el, 3), "roll_deg": round(self.target_roll, 3)},
            "com_local_m": [round(v, 6) for v in com],
            "total_mass_kg": round(mass, 3),
            "propellant_mass_kg": round(sum(float(_mass_props(p)["propellant_capacity_kg"]) * self.prop_state.get(int(p["uid"]), 1.0) for p in self.analysis["parts"]), 3),
            "altitude_m": round(self.altitude_m, 3),
            "vertical_speed_m_s": round(self.vy, 3),
            "speed_m_s": round(speed, 3),
            "engines": engines,
            "parts": parts_state,
            "control_authority": bool(ctrl_alive),
            "controlled_assembly_id": (0 if ctrl_alive else None),
            "primary_controller_uid": (all_ctrl[0] if all_ctrl else None),
            "connections": conns_out,
            "crashed": bool(self.landed),
            "landed": bool(self.landed),
            "controls": {"throttle": round(float(self.throttle), 4)},
            "launch_site": dict(self.LAUNCH_SITE),
            "surface_speed_m_s": round(speed, 3),
            "orbital_speed_m_s": None,
            "assemblies": [{
                "id": 0, "primary": True, "alive": bool(ctrl_alive and not self.landed),
                "controlled": bool(ctrl_alive), "control_capable": True, "controller_uids": ctrl_uids,
                "on_ground": bool(self.landed),
                "part_uids": sorted(self.primary_uids),
                "mass_kg": round(mass, 3),
                "position_frame_m": [round(v, 5) for v in self.com_world],
                "velocity_frame_m_s": [round(self.vx, 4), round(self.vy, 4), round(self.vz, 4)],
                "attitude": [round(q_att[0], 6), round(q_att[1], 6), round(q_att[2], 6), round(q_att[3], 6)],
                "min_altitude_m": round(max(0.0, float(self.com_world[1]) + self._min_local_y() - float(com[1])), 3),
            }] + [{
                "id": int(a["id"]), "primary": False, "alive": bool(a.get("alive")),
                "controlled": False, "control_capable": False, "controller_uids": [],
                "on_ground": bool(a.get("landed", False)),
                "part_uids": list(a["part_uids"]), "mass_kg": float(a["mass_kg"]),
                "position_frame_m": [round(float(v), 4) for v in a["position_frame_m"]],
                "velocity_frame_m_s": [round(float(v), 4) for v in a["velocity_frame_m_s"]],
                "attitude": list(a.get("attitude") or [1.0, 0.0, 0.0, 0.0]),
                "min_altitude_m": float(a.get("min_altitude_m", 0.0)),
            } for a in self.free_assemblies],
            "core_com_contract": True,
            "core_mock": True,
        }

    # ------------------------------------------------------------------ trajectory (mock core)
    def _eci_for(self, altitude_m: float, along_rad: float) -> List[float]:
        R = self.EARTH_RADIUS_M
        r = R + max(0.0, float(altitude_m))
        # orbit in the X-Y plane for a clear side-on planet view; launch site at +X
        return [round(r * math.cos(along_rad), 2), round(r * math.sin(along_rad), 2), round(0.15 * r * math.sin(along_rad * 0.7), 2)]

    def _push_history(self, force: bool = False) -> None:
        alt = float(self.altitude_m)
        along = 0.001 * float(self.com_world[2]) + 0.0004 * float(self.t_s) + 0.00005 * float(self.com_world[0])
        if force or self.t_s - self._history_t >= 0.5 or not self._history:
            self._history_t = self.t_s
            self._history.append({"t_rel_s": round(self.t_s, 2), "position_eci_m": self._eci_for(alt, along)})
            if len(self._history) > 600:
                self._history = self._history[-600:]

    def _build_trajectory(self) -> Dict[str, Any]:
        if self.trajectory_unavailable:
            return {}
        R = self.EARTH_RADIUS_M
        alt = float(self.altitude_m)
        along_now = 0.001 * float(self.com_world[2]) + 0.0004 * float(self.t_s) + 0.00005 * float(self.com_world[0])
        pos_eci = self._eci_for(alt, along_now)
        vel_eci = self._eci_for(max(0.1, alt + self.vy), along_now + 0.00002 * max(1.0, abs(self.vx + self.vz)))
        # predicted: deterministic ballistic parabola from current altitude/vertical speed
        pred: List[Dict[str, Any]] = []
        vy = max(0.0, float(self.vy))
        # if falling (vy<=0) use an imagined remaining arc for an ascent/descent picture
        if vy <= 0.1:
            vy = max(15.0, abs(self.vy))
        g = 9.80665 * 0.72
        dt = 0.6
        apo = alt
        for i in range(1, 80):
            tt = i * dt
            h = alt + vy * tt - 0.5 * g * tt * tt
            if h < 0.0:
                h = 0.0
                apo = max(apo, 0.0)
                pred.append({"t_rel_s": round(tt, 2), "position_eci_m": self._eci_for(h, along_now + 0.0006 * tt * (1.0 + 0.05 * tt))})
                break
            apo = max(apo, h)
            pred.append({"t_rel_s": round(tt, 2), "position_eci_m": self._eci_for(h, along_now + 0.0006 * tt * (1.0 + 0.05 * tt))})
        peri = 0.0
        speed = math.sqrt(self.vx * self.vx + self.vy * self.vy + self.vz * self.vz)
        return {
            "body": "Earth",
            "earth_radius_m": R,
            "mu_m3_s2": 398600441800000.0,
            "frame": "eci",
            "position_eci_m": pos_eci,
            "velocity_eci_m_s": vel_eci,
            "altitude_m": round(alt, 2),
            "speed_m_s": round(speed, 2),
            "apoapsis_altitude_m": round(apo, 1),
            "periapsis_altitude_m": round(peri, 1),
            "history": copy.deepcopy(self._history),
            "predicted": pred,
            "core_mock": True,
        }
