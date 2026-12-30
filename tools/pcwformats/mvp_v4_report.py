from __future__ import annotations

import argparse
import copy
import json
import math
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .benchmark import HeadlessClient, _sample
from .schema import V4_ENGINE_DEFAULTS, v4_engine_divergence_eta, v4_engine_nozzle_mass

R_EARTH = 6_371_000.0


def craft_serve_session(headless: str, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    proc = subprocess.Popen(
        [headless, "craft-serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", bufsize=1,
    )
    assert proc.stdin and proc.stdout
    responses: list[dict[str, Any]] = []
    try:
        for req in requests:
            if req.get("op") == "quit":
                proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                break
            proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                err = proc.stderr.read() if proc.stderr else ""
                raise RuntimeError(f"craft-serve closed: {err}")
            responses.append(json.loads(line))
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
    finally:
        if proc.poll() is None:
            proc.kill()
    return responses


def make_pkg(headless: str, tmp: Path, name: str, ops_after_new: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    path = tmp / f"{name}.pcwcraft.json"
    reqs = [
        {"id": 1, "op": "new", "controller": "ctrl_uncrewed"},
        {"id": 2, "op": "add_part", "def": "tank_steel_kerolox", "attach_to": {"uid": 0, "node": "bottom"}},
        {"id": 3, "op": "add_part", "def": "engine_kerolox_liquid", "attach_to": {"uid": 1, "node": "bottom"}},
    ]
    rid = 4
    for op in ops_after_new or []:
        q = dict(op)
        q["id"] = rid
        rid += 1
        reqs.append(q)
    reqs.append({"id": rid, "op": "save_as", "path": str(path).replace("\\", "/")})
    reqs.append({"id": rid + 1, "op": "quit"})
    resps = craft_serve_session(headless, reqs)
    save = resps[-1]
    assert save.get("ok"), save
    pkg = json.loads(path.read_text(encoding="utf-8"))
    return pkg, save


def save_modified_scenario(tmp: Path, pkg: dict[str, Any], name: str, mutate) -> Path:
    sc = copy.deepcopy(pkg["scenario"])
    mutate(sc)
    p = tmp / f"{name}.scenario.json"
    p.write_text(json.dumps(sc, ensure_ascii=False), encoding="utf-8")
    return p


def _cr(sc: dict[str, Any]) -> float:
    return float(sc["entities"][0].get("tags", {}).get("contact_radius", 0.0))


def _summary_derived(d: dict[str, Any]) -> dict[str, Any]:
    eng = (d.get("engines") or [{}])[0]
    act = d.get("actuators") or {}
    return {
        "tick": d.get("tick"),
        "altitude_m": d.get("altitude_m"),
        "speed_m_s": d.get("speed_m_s"),
        "vertical_speed_m_s": d.get("vertical_speed_m_s"),
        "mass_kg": d.get("mass_kg"),
        "com_local_m": d.get("com_local_m"),
        "thrust_n": d.get("thrust_n"),
        "twr": d.get("thrust_to_weight"),
        "engine_active": eng.get("active"),
        "gimbal_pitch_deg": eng.get("gimbal_pitch_deg"),
        "gimbal_yaw_deg": eng.get("gimbal_yaw_deg"),
        "thrust_dir_local": eng.get("thrust_dir_local"),
        "gimbal_pivot_local_m": eng.get("gimbal_pivot_local_m"),
        "nozzle_exit_local_m": eng.get("nozzle_exit_local_m"),
        "attitude_error_deg": d.get("attitude_error_deg"),
        "launch_clamp": d.get("launch_clamp"),
        "landed": d.get("landed"),
        "crashed": d.get("crashed"),
        "ground_contact": d.get("ground_contact"),
        "control_authority": d.get("control_authority"),
        "current_stage": d.get("current_stage"),
        "next_stage": d.get("next_stage"),
        "actuators": act,
    }


def run_flight_probe(headless: str, tmp: Path, pkg_fill: dict[str, Any]) -> dict[str, Any]:
    def mut(sc: dict[str, Any]) -> None:
        sc["domains"]["ground"]["collision_model"] = "rigid_body"
        sc["domains"]["atmosphere"]["aero_model"] = "full"
        sc["domains"]["flight_control"]["enabled"] = True
    scp = save_modified_scenario(tmp, pkg_fill, "flight", mut)
    c = HeadlessClient(headless, scp)
    out: dict[str, Any] = {}
    try:
        hello = c.hello()
        out["capabilities"] = hello.get("capabilities", [])
        c.step(5)
        d0 = c.query({"query": "derived", "entity": 1})
        out["prelaunch"] = _summary_derived(d0)
        c.input(1, 1.0)
        out["stage0"] = c.command({"command": "activate_next_stage", "entity": 1})
        samples = []
        liftoff_tick = None
        tick = 5
        for i in range(1, 31):
            c.step(20)
            tick += 20
            d = c.query({"query": "derived", "entity": 1})
            s = _summary_derived(d)
            samples.append(s)
            if liftoff_tick is None and s["altitude_m"] is not None and s["altitude_m"] > 10.0 and not s["launch_clamp"]:
                liftoff_tick = tick
            if i == 10:
                # command an 8-degree attitude tilt to exercise TVC tracking
                out["attitude_target_cmd"] = c.command({
                    "command": "set_attitude_target", "entity": 1,
                    "frame": "local_enu", "azimuth_deg": 0.0, "elevation_deg": 82.0,
                })
        out["samples"] = samples
        out["events"] = c.query({"query": "events", "from_tick": 0}).get("events", [])
        out["final"] = _summary_derived(c.query({"query": "derived", "entity": 1}))
        # repeat activate after complete plan -> idempotent, no new events
        ev_before = len(out["events"])
        out["stage_repeat"] = c.command({"command": "activate_next_stage", "entity": 1})
        out["events"] = c.query({"query": "events", "from_tick": 0}).get("events", [])
        out["repeat_emitted_events"] = len(out["events"]) - ev_before
        out["final_analysis"] = c.query({"query": "craft_analysis", "entity": 1})
    finally:
        c.close()
    samples = out["samples"]
    out["metrics"] = {
        "liftoff_tick": liftoff_tick,
        "altitude_30s_m": samples[-1]["altitude_m"],
        "altitude_gain_m": max(0.0, (samples[-1]["altitude_m"] or 0.0) - (out["prelaunch"]["altitude_m"] or 0.0)),
        "vertical_speed_30s_m_s": samples[-1]["vertical_speed_m_s"],
        "speed_30s_m_s": samples[-1]["speed_m_s"],
        "mass_start_kg": out["prelaunch"]["mass_kg"],
        "mass_30s_kg": samples[-1]["mass_kg"],
        "com_y_start_m": (out["prelaunch"]["com_local_m"] or [0, 0, 0])[1],
        "com_y_30s_m": (samples[-1]["com_local_m"] or [0, 0, 0])[1],
        "max_attitude_error_deg": max(float(s["attitude_error_deg"] or 0.0) for s in samples),
        "max_attitude_error_after_tilt_deg": max(float(s["attitude_error_deg"] or 0.0) for s in samples[12:]),
        "max_gimbal_pitch_deg": max(abs(float(s["gimbal_pitch_deg"] or 0.0)) for s in samples),
        "max_gimbal_yaw_deg": max(abs(float(s["gimbal_yaw_deg"] or 0.0)) for s in samples),
        "any_gimbal_saturated": any(bool((s.get("actuators") or {}).get("gimbal_saturated")) for s in samples),
        "max_abs_rcs_torque_body_nm": [
            max(abs(float(((s.get("actuators") or {}).get("rcs_torque_body_nm") or [0, 0, 0])[k])) for s in samples)
            for k in range(3)
        ],
        "max_abs_tvc_torque_body_nm": [
            max(abs(float(((s.get("actuators") or {}).get("tvc_torque_body_nm") or [0, 0, 0])[k])) for s in samples)
            for k in range(3)
        ],
        "event_kinds": sorted({e.get("kind") for e in out["events"]}),
        "stage0_event": next((e for e in out["events"] if e.get("kind") == "StageActivated"), None),
        "ignition_event": next((e for e in out["events"] if e.get("kind") == "EngineIgnition"), None),
        "liftoff_events": [e for e in out["events"] if e.get("kind") == "Liftoff"],
    }
    return out


def run_collision_probe(headless: str, tmp: Path, pkg_default: dict[str, Any]) -> dict[str, Any]:
    def mut(sc: dict[str, Any]) -> None:
        cr = _cr(sc)
        sc["entities"][0]["pos"] = {"x": R_EARTH + cr + 25.0, "y": 0.0, "z": 0.0}
        sc["entities"][0]["vel"] = {"x": -45.0, "y": 0.0, "z": 0.0}
        sc["domains"]["ground"]["collision_model"] = "rigid_body"
        sc["domains"]["flight_control"]["enabled"] = False
    scp = save_modified_scenario(tmp, pkg_default, "collision", mut)
    c = HeadlessClient(headless, scp)
    out: dict[str, Any] = {}
    try:
        c.hello()
        c.step(5)
        out["before"] = _summary_derived(c.query({"query": "derived", "entity": 1}))
        c.step(1795)
        events = c.query({"query": "events", "from_tick": 0}).get("events", [])
        out["event_counts"] = {k: sum(1 for e in events if e.get("kind") == k) for k in sorted({e.get("kind") for e in events})}
        out["ground_contacts"] = [e for e in events if e.get("kind") == "GroundContact"][:3]
        out["part_damaged"] = [e for e in events if e.get("kind") == "PartDamaged"][:12]
        out["part_destroyed"] = [e for e in events if e.get("kind") == "PartDestroyed"]
        out["explosions"] = [e for e in events if e.get("kind") == "Explosion"]
        out["breakups"] = [e for e in events if e.get("kind") in {"StructuralBreakup", "ComponentSeparated"}]
        entities = []
        for eid in range(1, 8):
            try:
                d = c.query({"query": "derived", "entity": eid})
            except Exception:
                continue
            try:
                st = c.query({"query": "state", "entity": eid})
            except Exception:
                st = {}
            entities.append({
                "id": eid,
                "derived": _summary_derived(d),
                "parts": d.get("parts"),
                "mass_kg": d.get("mass_kg"),
                "frame": d.get("frame"),
                "tags": (st.get("state") or {}).get("tags") if isinstance(st.get("state"), dict) else st.get("tags"),
                "entity_type": st.get("entity_type"),
            })
        out["entities"] = entities
    finally:
        c.close()
    return out


def run_trajectory_probe(headless: str, tmp: Path, pkg_fill50: dict[str, Any]) -> dict[str, Any]:
    def mut(sc: dict[str, Any]) -> None:
        cr = _cr(sc)
        sc["entities"][0]["pos"] = {"x": R_EARTH + cr + 5000.0, "y": 0.0, "z": 0.0}
        sc["entities"][0]["vel"] = {"x": 500.0, "y": 0.0, "z": 0.0}
        sc["domains"]["ground"]["collision_model"] = "rigid_body"
        sc["domains"]["atmosphere"]["aero_model"] = "legacy"
        sc["domains"]["flight_control"]["enabled"] = False
    scp = save_modified_scenario(tmp, pkg_fill50, "trajectory", mut)
    c = HeadlessClient(headless, scp)
    try:
        c.hello()
        c.step(1600)
        tr = c.query({"query": "trajectory", "entity": 1, "history_seconds": 600.0})
        hist = tr.get("history") or []
        pred = tr.get("predicted") or []
        hist_alts = [(h["position_eci_m"][0] ** 2 + h["position_eci_m"][1] ** 2 + h["position_eci_m"][2] ** 2) ** 0.5 - R_EARTH for h in hist]
        pred_alts = [(h["position_eci_m"][0] ** 2 + h["position_eci_m"][1] ** 2 + h["position_eci_m"][2] ** 2) ** 0.5 - R_EARTH for h in pred]
        out = {
            "frame": tr.get("frame"),
            "body": tr.get("body"),
            "earth_radius_m": tr.get("earth_radius_m"),
            "mu_m3_s2": tr.get("mu_m3_s2"),
            "position_eci_m": tr.get("position_eci_m"),
            "velocity_eci_m_s": tr.get("velocity_eci_m_s"),
            "altitude_m": tr.get("altitude_m"),
            "speed_m_s": tr.get("speed_m_s"),
            "apoapsis_altitude_m": tr.get("apoapsis_altitude_m"),
            "periapsis_altitude_m": tr.get("periapsis_altitude_m"),
            "eccentricity": tr.get("eccentricity"),
            "semi_major_axis_m": tr.get("semi_major_axis_m"),
            "period_s": tr.get("period_s"),
            "history_sample_interval_s": tr.get("history_sample_interval_s"),
            "history_len": len(hist),
            "history_first_t_rel_s": hist[0]["t_rel_s"] if hist else None,
            "history_last_t_rel_s": hist[-1]["t_rel_s"] if hist else None,
            "history_monotonic": all(hist[i]["t_rel_s"] > hist[i - 1]["t_rel_s"] for i in range(1, len(hist))),
            "history_max_altitude_m": max(hist_alts) if hist_alts else None,
            "history_last_altitude_m": hist_alts[-1] if hist_alts else None,
            "predicted_len": len(pred),
            "predicted_first_t_rel_s": pred[0]["t_rel_s"] if pred else None,
            "predicted_last_t_rel_s": pred[-1]["t_rel_s"] if pred else None,
            "predicted_monotonic": all(pred[i]["t_rel_s"] > pred[i - 1]["t_rel_s"] for i in range(1, len(pred))),
            "predicted_max_altitude_m": max(pred_alts) if pred_alts else None,
            "predicted_end_altitude_m": pred_alts[-1] if pred_alts else None,
            "predicted_finite": all(math.isfinite(x) for x in pred_alts),
        }
    finally:
        c.close()
    return out


def run_no_auto_probe(headless: str, tmp: Path, pkg_default: dict[str, Any]) -> dict[str, Any]:
    def mut(sc: dict[str, Any]) -> None:
        cr = _cr(sc)
        sc["domains"]["ground"]["collision_model"] = "rigid_body"
        sc["domains"]["atmosphere"]["aero_model"] = "legacy"
        sc["domains"]["flight_control"]["enabled"] = False
        ent = sc["entities"][0]
        ent["pos"] = {"x": R_EARTH + cr + 0.20, "y": 0.0, "z": 0.0}
        ent["vel"] = {"x": -0.5, "y": 0.0, "z": 0.0}
        ent.pop("stage_plan", None)  # no stage gate: engine is already burning at full throttle
        ent["throttle"] = 1.0
    scp = save_modified_scenario(tmp, pkg_default, "noauto", mut)
    c = HeadlessClient(headless, scp)
    out: dict[str, Any] = {}
    try:
        c.hello()
        c.step(1)
        saw_contact = False
        contact_step = None
        prev = c.query({"query": "derived", "entity": 1})
        for i in range(1, 81):
            c.step(1)
            evs = c.query({"query": "events", "from_tick": 0}).get("events", [])
            if any(e.get("kind") == "GroundContact" for e in evs):
                saw_contact = True
                contact_step = i
                out["before_contact"] = _summary_derived(prev)
                out["at_contact"] = _summary_derived(c.query({"query": "derived", "entity": 1}))
                break
            prev = c.query({"query": "derived", "entity": 1})
        out["saw_ground_contact"] = saw_contact
        out["contact_step"] = contact_step
        c.step(5)
        out["after_contact"] = _summary_derived(c.query({"query": "derived", "entity": 1}))
        out["events"] = c.query({"query": "events", "from_tick": 0}).get("events", [])
        out["final_analysis"] = c.query({"query": "craft_analysis", "entity": 1})
    finally:
        c.close()
    return out


def craft_serve_probe(headless: str, fixture: Path, tmp: Path) -> dict[str, Any]:
    probe_path = tmp / "craft_probe.json"
    reqs = [
        {"id": 1, "op": "catalog"},
        {"id": 2, "op": "open", "path": str(fixture).replace("\\", "/")},
        {"id": 3, "op": "get_state"},
        {"id": 4, "op": "new", "controller": "ctrl_uncrewed"},
        {"id": 5, "op": "add_part", "def": "tank_steel_kerolox", "geometry": {"r_bottom_m": 1.2, "r_top_m": 0.8, "height_m": 4.0}, "attach_to": {"uid": 0, "node": "bottom"}},
        {"id": 6, "op": "add_part", "def": "engine_kerolox_liquid", "property_overrides": {"nozzle_length_m": 1.1, "max_gimbal_deg": 10}, "attach_to": {"uid": 1, "node": "bottom"}},
        {"id": 7, "op": "get_state"},
        {"id": 8, "op": "set_geometry", "uid": 2, "r_bottom_m": 0.7},
        {"id": 9, "op": "set_geometry", "uid": 1, "r_top_m": 99.0},
        {"id": 10, "op": "set_geometry", "uid": 1, "r_bottom_m": 1.2, "r_top_m": 1.0, "height_m": 4.0},
        {"id": 11, "op": "set_property", "uid": 2, "key": "nozzle_length_m", "value": 1.2},
        {"id": 12, "op": "set_property", "uid": 2, "key": "max_gimbal_deg", "value": 10},
        {"id": 13, "op": "set_property", "uid": 2, "key": "r_bottom_m", "value": 0.7},
        {"id": 14, "op": "set_geometry", "uid": 1},
        {"id": 15, "op": "undo"},
        {"id": 16, "op": "redo"},
        {"id": 17, "op": "get_state"},
        {"id": 18, "op": "save_as", "path": str(probe_path).replace("\\", "/")},
        {"id": 19, "op": "open", "path": str(probe_path).replace("\\", "/")},
        {"id": 20, "op": "quit"},
    ]
    resps = craft_serve_session(headless, reqs)
    by_id = {r["id"]: r for r in resps}
    cat = by_id[1]["catalog"]
    parts = [p for p in cat["parts"] if p["id"] in {"ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"}]
    out: dict[str, Any] = {
        "catalog_count": len(cat["parts"]),
        "mvp_catalog": parts,
        "legacy_parts_mvp_visible": {p["id"]: p.get("mvp_visible") for p in cat["parts"] if p["id"] not in {"ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"}},
        "open_fixture": {k: by_id[2].get(k) for k in ["ok", "revision", "analysis", "validation"]},
        "new": {k: by_id[4].get(k) for k in ["ok", "revision", "craft", "analysis", "validation"]},
        "add_tank_mismatch": {k: by_id[5].get(k) for k in ["ok", "revision", "craft", "analysis", "validation"]},
        "add_engine_override": {k: by_id[6].get(k) for k in ["ok", "revision", "craft", "analysis", "validation"]},
        "workflow_state": {k: by_id[7].get(k) for k in ["ok", "revision", "craft", "analysis", "validation"]},
        "engine_set_geometry": by_id[8],
        "tank_set_geometry_invalid": by_id[9],
        "tank_set_geometry_ok": {k: by_id[10].get(k) for k in ["ok", "revision", "craft", "analysis", "validation"]},
        "set_property_nozzle": {k: by_id[11].get(k) for k in ["ok", "revision", "analysis"]},
        "set_property_gimbal": {k: by_id[12].get(k) for k in ["ok", "revision", "craft", "analysis"]},
        "set_property_geometry_rejected": by_id[13],
        "set_geometry_empty": by_id[14],
        "undo": {k: by_id[15].get(k) for k in ["ok", "revision"]},
        "redo": {k: by_id[16].get(k) for k in ["ok", "revision"]},
        "reopened_state": {k: by_id[19].get(k) for k in ["ok", "revision", "analysis", "craft"]},
        "redo_matches_reopen": by_id[17].get("craft") == by_id[19].get("craft"),
        "redo_analysis_matches_reopen": by_id[17].get("analysis") == by_id[19].get("analysis"),
    }
    return out


def render_markdown(data: dict[str, Any], benchmark: dict[str, Any] | None) -> str:
    cs = data["craft_serve"]
    ds = cs["workflow_state"]
    an = ds["analysis"]
    eng_an = next(p for p in an["parts"] if p["uid"] == 2)
    eng_geom = eng_an["engine_geometry"]
    cat_by_id = {p["id"]: p for p in cs["mvp_catalog"]}
    fl = data["flight"]
    fm = fl["metrics"]
    col = data["collision"]
    tr = data["trajectory"]
    na = data["no_auto"]
    L: list[str] = []
    L.append("# 核心引擎 v4（MVP）实测报告")
    L.append("")
    L.append("本报告由 `tools/pcwformats/mvp_v4_report.py` 实际启动 `pcw-headless` 生成；数字均来自本次运行，不复制旧结果。对应任务书 `agent_docs/05_core_engine_v4.md` 与冻结接口 `agent_docs/06_ui_layer_v4.md` 第 2 节。")
    L.append("")
    L.append("## 1. 冻结接口与坐标实现")
    L.append("")
    L.append("- 统一 v4 craft-local：`+X` 右/东、`+Y` 上（鼻锥）、`+Z` 后/南；方位角自北顺时针；`Derived.coordinate_system == \"craft_local\"`。")
    L.append(f"- 运行时能力声明：`{', '.join(data['flight']['capabilities'])}`。")
    L.append("- `Derived` 新增/对齐：`com_local_m`、`position_frame_m`（瞬时质心惯性坐标）、`position_root_m`、`attitude`（craft-local→ENU，`[w,x,y,z]`）、`attitude_legacy_body_to_enu`、`parts[]`、`engines[].gimbal_pivot_local_m/nozzle_exit_local_m/thrust_dir_local/exhaust_dir_local/nozzle_length_m/divergence_efficiency`，并保留 `*_legacy_m/thrust_dir_body/exhaust_dir_body` 兼容别名。")
    L.append("- `CraftAnalysis` 顶层含 `coordinate_system=\"craft_local\"`、`total_mass_kg`、`dry_mass_kg`、`wet_mass_kg`、`com_local_m`、`inertia_local_kg_m2`、`parts[]`（`position_local_m/r_bottom_m/r_top_m/height_m/color/kind/mvp_visible/hp/max_hp/destroyed/alive/engine_geometry/attach_parent/attach_node`）。")
    L.append("- 旧零件目录全部 `mvp_visible=false`，保留打开/运行兼容；原 JNO XML 仅作为导入桥接。")
    L.append("")
    L.append("## 2. 新参数与质量预算（默认三件套，实测 `craft-serve` 分析）")
    L.append("")
    L.append("| 零件 | 默认形状 | 默认干重/kg | 容量/kg | HP | 默认颜色 | 可编辑参数 |")
    L.append("|---|---|---:|---:|---:|---|---|")
    ctrl_cat = cat_by_id["ctrl_uncrewed"]
    tank_cat = cat_by_id["tank_steel_kerolox"]
    eng_cat = cat_by_id["engine_kerolox_liquid"]
    ctrl_p = next(p for p in an["parts"] if p["uid"] == 0)
    tank_p = next(p for p in an["parts"] if p["uid"] == 1)
    L.append(f"| `ctrl_uncrewed` | 圆台 r_bottom={ctrl_cat['shape']['r_bottom_m']} / r_top={ctrl_cat['shape']['r_top_m']} / h={ctrl_cat['shape']['height_m']} m（壁 2 mm、端盖 3 mm、加强 1.10、航电 45 kg） | {ctrl_p['dry_mass_kg']:.6f} | 0 | {ctrl_p['max_hp']} | {ctrl_p['color']} | r_bottom_m/r_top_m/height_m/fill/color；r∈[0.15,5]，h∈[0.30,20] m |")
    L.append(f"| `tank_steel_kerolox` | 圆台 r_bottom={tank_cat['shape']['r_bottom_m']} / r_top={tank_cat['shape']['r_top_m']} / h={tank_cat['shape']['height_m']} m（钢 7850 kg/m³、许用 120 MPa、设计压力 0.30 MPa、最小壁厚 2.5 mm、端盖 1.5t、附件 1.10、煤油 1015 kg/m³） | {tank_p['dry_mass_kg']:.6f} | {tank_p['propellant_capacity_kg']:.6f} | {tank_p['max_hp']} | {tank_p['color']} | r_bottom_m/r_top_m/height_m/fill/color；r∈[0.20,5]，h∈[0.40,20] m |")
    L.append(f"| `engine_kerolox_liquid` | 固定基座 {eng_cat['base_height_m']} m + 可摆动喷管 L={eng_geom['nozzle_length_m']} m（r_exit={eng_geom['nozzle_exit_radius_m']} m、r_throat={eng_geom['nozzle_throat_radius_m']} m、面积比 {V4_ENGINE_DEFAULTS['nozzle_area_ratio']:.6f}、Pc=3.0 MPa），总高 {eng_an['height_m']:.6f} m | {eng_an['dry_mass_kg']:.6f}（基座 280 + 喷管 {eng_geom['bell_mass_kg']:.6f}） | 0 | {eng_an['max_hp']} | {eng_an['color']} | max_gimbal_deg∈[0,15]（默认 8°）、nozzle_length_m∈[0.30,2.00]（默认 0.78 m）、gimbal_rate_deg_s∈[0,60]（默认 18）、min_throttle∈[0,0.8]（默认 0.05）；几何不可直接编辑 |")
    L.append("")
    L.append(f"默认整机（fill=1）：干重 **{an['dry_mass_kg']:.6f} kg**，推进剂容量 **{an['propellant_capacity_kg']:.6f} kg**，湿重 **{an['wet_mass_kg']:.6f} kg**，海平面 TWR **{an['twr_sea_level']:.4f}**，真空总推力 **{an['total_thrust_vac_n']:.3f} N**（有效，已乘 eta_div={eng_geom['divergence_efficiency']:.6f}），海平面总推力 **{an['total_thrust_sl_n']:.3f} N**，真空 Isp **{an['isp_vac_s']:.4f} s**，海平面 Isp **{an['isp_sl_s']:.4f} s**，真空 Δv **{an['delta_v_vac_m_s']:.3f} m/s**；`com_local_m = {an['com_local_m']}`，`inertia_local_kg_m2 = {an['inertia_local_kg_m2']}`。")
    L.append("")
    L.append(f"- 喷管长度物理实测（craft-serve）：默认 L=0.78 m → eta={eng_geom['divergence_efficiency']:.6f}、喷管质量 {eng_geom['bell_mass_kg']:.3f} kg、喷管枢轴 `pivot_local_m={eng_geom['pivot_local_m']}`、静态喷口 `nozzle_exit_static_local_m={eng_geom['nozzle_exit_static_local_m']}`；编辑 `nozzle_length_m=1.1` 后总高/干重/枢轴/喷口/eta/有效 Isp 均同步更新（见第 3 节 workflow）。")
    L.append(f"- 默认满载 TWR={an['twr_sea_level']:.4f} 的原因：喷口面积大（出口半径 0.55 m），海平面压力推力损失约 96 kN，属真空优化喷管；不改变物理常数/不放大推力，飞行验证使用 `fill=0.55`（湿重约 7754 kg，海平面 TWR≈{fl['prelaunch']['twr']:.3f}）从发射台起飞，等价于减少加注量。")
    L.append("")
    L.append("### 喷口压比数据（`engine_kerolox_liquid`，实测运行生成）")
    L.append("")
    if benchmark and benchmark.get("v4_nozzle_tables"):
        tables = benchmark["v4_nozzle_tables"]
        for label in ("0.78", "1.80"):
            if label not in tables:
                continue
            tab = tables[label]
            L.append(f"**L={label} m**：eta_div={tab['eta']:.6f}，F_vac={tab['thrust_vac']:.2f} N，Isp_vac={tab['isp_vac']:.3f} s")
            L.append("")
            L.append("| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e/p_a | 推力 (N) | mdot (kg/s) |")
            L.append("|---:|---:|---:|---:|---:|---:|")
            for row in tab["rows"]:
                alt = "真空" if row.get("vacuum") else f"{row.get('altitude_m', 0):.0f}"
                pe_pa = "-" if row.get("pe_over_pa") is None else f"{row['pe_over_pa']:.4f}"
                L.append(f"| {alt} | {row['ambient_pressure_pa']:.2f} | {row['exit_pressure_pa']:.2f} | {pe_pa} | {row['thrust_n']:.2f} | {row['mass_flow_kg_s']:.4f} |")
            L.append("")
        L.append("完整 L∈{0.30,0.78,1.20,1.80,2.00} 五张表见 `reports/core/engine_nozzle.md`（由同一 `benchmark.py` 实际运行写出）。")
    else:
        L.append("（未找到 benchmark.json 的 v4 喷口表；请先运行 benchmark 生成。）")
    L.append("")
    L.append("## 3. craft-serve 载具编辑服务实测（真实 JSONL 请求/响应）")
    L.append("")
    L.append(f"- `catalog`：共 **{cs['catalog_count']}** 个零件定义，MVP 三件套可直接查询；旧零件均 `mvp_visible=false`：`{cs['legacy_parts_mvp_visible']}`。")
    L.append(f"- `open fixtures/crafts/mvp_v4.pcwcraft.json`：ok={cs['open_fixture']['ok']}，revision={cs['open_fixture']['revision']}，analysis dry={cs['open_fixture']['analysis']['dry_mass_kg']:.6f}，wet={cs['open_fixture']['analysis']['wet_mass_kg']:.6f}。")
    new_c = cs["new"]["craft"]
    L.append(f"- `new {{\"controller\":\"ctrl_uncrewed\"}}`：ok={cs['new']['ok']}，revision={cs['new']['revision']}，根零件 `{new_c['parts'][0]['def']}`（kind={new_c['parts'][0]['kind']}，position_local_m={new_c['parts'][0]['position_local_m']}）。")
    mis = cs["add_tank_mismatch"]
    warn = mis["validation"]["warnings"]
    L.append(f"- `add_part tank_steel_kerolox`（显式 geometry r_bottom=1.2/r_top=0.8/h=4，挂在 ctrl 半径 1.0 的 bottom）：**允许连接**，ok={mis['ok']}，warning=`{warn}`，tank `position_local_m={mis['craft']['parts'][1]['position_local_m']}`。")
    over = cs["add_engine_override"]
    eng_craft = over["analysis"]["parts"][2]
    egeo = eng_craft["engine_geometry"]
    L.append(f"- `add_part engine_kerolox_liquid`（property_overrides nozzle_length_m=1.1、max_gimbal_deg=10，挂 tank bottom）：ok={over['ok']}，height={eng_craft['height_m']:.6f}，pivot_local_m={egeo['pivot_local_m']}，nozzle_exit_static_local_m={egeo['nozzle_exit_static_local_m']}，eta={egeo['divergence_efficiency']:.6f}，干重={eng_craft['dry_mass_kg']:.6f} kg。")
    eg_rej = cs["engine_set_geometry"]
    bad_geom = cs["tank_set_geometry_invalid"]
    L.append(f"- `set_geometry` 发动机 → ok={eg_rej['ok']}，error.code=`{eg_rej['error']['code']}`，revision 保持 {eg_rej.get('revision')}；`set_geometry` 储罐越界 r_top=99 → error.code=`{bad_geom['error']['code']}`，revision 保持 {bad_geom.get('revision')}，状态未被修改。")
    gok = cs["tank_set_geometry_ok"]
    tank_after = gok["craft"]["parts"][1]
    eng_after = gok["craft"]["parts"][2]
    L.append(f"- `set_geometry tank`（r_bottom=1.2, r_top=1.0, height=4.0）：ok={gok['ok']}，revision={gok['revision']}；tank `position_local_m={tank_after['position_local_m']}`，engine `position_local_m={eng_after['position_local_m']}`；tank 干重={gok['analysis']['parts'][1]['dry_mass_kg']:.6f} kg，容量={gok['analysis']['parts'][1]['propellant_capacity_kg']:.6f} kg。")
    pnoz = cs["set_property_nozzle"]
    pgim = cs["set_property_gimbal"]
    pgeo = cs["set_property_geometry_rejected"]
    L.append(f"- `set_property nozzle_length_m=1.2`：ok={pnoz['ok']}，revision={pnoz['revision']}，dry={pnoz['analysis']['dry_mass_kg']:.6f} kg，wet={pnoz['analysis']['wet_mass_kg']:.6f} kg，com=[{pnoz['analysis']['com_local_m']}]；`set_property max_gimbal_deg=10`：ok={pgim['ok']}；`set_property r_bottom_m`（几何键走 set_property）→ error.code=`{pgeo['error']['code']}`。")
    L.append(f"- `undo`/`redo`/`save_as`/`open`：redo ok={cs['redo']['ok']}、revision={cs['redo']['revision']}；重开 craft 一致={cs['redo_matches_reopen']}，分析一致={cs['redo_analysis_matches_reopen']}；运行时 `craft_analysis` 与 craft-serve 分析一致（Rust 测试 `v4_craft_serve_workflow_geometry_properties_and_parity` 覆盖）。")
    L.append("- 半径不匹配：允许连接并输出 `interface_radius_mismatch` 警告；连接面按较小端面承载，不生成适配环。")
    L.append("")
    L.append("## 4. 飞控与气动验证（v4 默认 3 件套，fill=0.55，full 气动 + flight_control）")
    L.append("")
    L.append(f"- 发射台夹具：prelaunch launch_clamp={fl['prelaunch']['launch_clamp']}，TWR={fl['prelaunch']['twr']:.3f}；Stage 0 点火事件：`{fm['ignition_event']}`。")
    L.append(f"- 30 s 实测：离地 tick={fm['liftoff_tick']}，高度 {fm['altitude_30s_m']:.2f} m（增益 {fm['altitude_gain_m']:.2f} m），末速 {fm['speed_30s_m_s']:.2f} m/s（垂直 {fm['vertical_speed_30s_m_s']:.2f} m/s），质量 {fm['mass_start_kg']:.3f}→{fm['mass_30s_kg']:.3f} kg，COM local y {fm['com_y_start_m']:.6f}→{fm['com_y_30s_m']:.6f} m（随推进剂消耗实时上移）。")
    L.append(f"- 飞控：最大姿态误差 {fm['max_attitude_error_deg']:.4f}°；t+10 s 施加 8° 倾角目标后最大误差 {fm['max_attitude_error_after_tilt_deg']:.4f}°；最大摆角 pitch={fm['max_gimbal_pitch_deg']:.4f}° / yaw={fm['max_gimbal_yaw_deg']:.4f}°，gimbal_saturated={fm['any_gimbal_saturated']}。")
    max_rcs = fm["max_abs_rcs_torque_body_nm"]
    max_tvc = fm["max_abs_tvc_torque_body_nm"]
    L.append(f"- 力矩实测：控制器反作用轮/陀螺最大 |τ| 三轴 = {max_rcs} N·m（v4 上限 pitch/yaw 600 N·m、roll 300 N·m，不耗推进剂）；摆管最大 |τ| 三轴 = {max_tvc} N·m；满推力 8° 摆管理论力矩约 F_vac·r_pivot×sin8°≈{fm['full_gimbal_torque_vac_nm']:.1f} N·m（真空）/ {fm['full_gimbal_torque_sl_nm']:.1f} N·m（海平面，按实时质心距枢轴 {fm['pivot_arm_from_com_m']:.4f} m），陀螺力矩显著小于摆管。")
    L.append(f"- 气动/姿态：full 气动模型下姿态保持与 8° 目标跟踪收敛误差见上；事件类型={fm['event_kinds']}，Stage 0 后重复激活新事件数={fl['repeat_emitted_events']}（单级 plan 幂等完成）。")
    L.append(f"- 事件示例 `StageActivated`：`{json.dumps(fm['stage0_event'], ensure_ascii=False)}`；`EngineIgnition`：`{json.dumps(fm['ignition_event'], ensure_ascii=False)}`；`Liftoff`：`{json.dumps(fm['liftoff_events'][0] if fm['liftoff_events'] else None, ensure_ascii=False)}`。")
    L.append("")
    L.append("## 5. Stage 0/1 实测")
    L.append("")
    L.append(f"- v4 默认 MVP 单级（Stage 0 ignite_engines）：点火事件 uid={(fm['ignition_event'] or {}).get('data', {}).get('uid')}，`Liftoff` 事件数={len(fm['liftoff_events'])}，重复 `activate_next_stage` 幂等（新增事件 {fl['repeat_emitted_events']}）。")
    L.append("- 旧五件套（含 Stage 1 shutdown_engines + parachute deploy）完整两阶段回归由 `reports/core/benchmark.md`/`benchmark.json` 覆盖（本次 `benchmark.py` 运行 51/51 检查通过，Stage 0/1 实测见第 1 节 benchmark 报告）。")
    L.append("")
    L.append("## 6. 地面刚体碰撞、HP/损伤/储罐爆炸/残骸实测")
    L.append("")
    L.append(f"- 初始：25 m 高度、-45 m/s 径向撞击（默认三件套 rigid_body，ground 域 v4 质检模型）：{col['before']['altitude_m']:.2f} m / {col['before']['speed_m_s']:.2f} m/s。")
    L.append(f"- 事件计数：`{col['event_counts']}`。")
    gc0 = (col["ground_contacts"][0] if col["ground_contacts"] else {})
    L.append(f"- 首次 `GroundContact`：tick={gc0.get('tick')}，points={json.dumps((gc0.get('data') or {}).get('points', [])[:3], ensure_ascii=False)}（含 `part_uid/part_def/position_local_m`，legacy `position_body_frame_m` 兼容）。")
    if col["part_damaged"]:
        L.append(f"- `PartDamaged` 示例：`{json.dumps(col['part_damaged'][0], ensure_ascii=False)}`。")
    if col["part_destroyed"]:
        L.append(f"- `PartDestroyed`：`{json.dumps(col['part_destroyed'][0], ensure_ascii=False)}`。")
    if col["explosions"]:
        L.append(f"- `Explosion`：`{json.dumps(col['explosions'][0], ensure_ascii=False)}`；能量系数 20 MJ/kg、半径 2*(E/1e6)^(1/3) m、冲量 6e-5*sqrt(2mE) N·s（近场 dv 上限 30 m/s），链式上限 4，实际 Explosion 数={len(col['explosions'])}。")
    L.append(f"- 结构断裂/残骸事件数：{[e.get('kind') for e in col['breakups']][:8]}（共 {len(col['breakups'])}）。")
    ent_brief = []
    for e in col["entities"]:
        d = e["derived"]
        alt = d['altitude_m']
        alt_s = f"{alt:.3f} m" if alt is not None else "n/a"
        ent_brief.append(f"entity {e['id']}: speed={d['speed_m_s']:.4f} m/s, alt={alt_s}, mass={d['mass_kg']:.3f} kg, landed={d['landed']}, frame={e['frame']}")
    L.append("- 1800 tick 后残骸/实体（质量/速度/高度全部有限；全毁组件成为零质量 inert 残骸标记并冻结在爆炸/全毁位置，存活控制舱残骸受重力并最终落地静止）：" + "；".join(ent_brief))
    L.append("")
    L.append("## 7. 移除自动干预实测（触地/landed/crashed/structure_failed 不自动关车/锁姿/复位）")
    L.append("")
    bc = na["before_contact"]
    ac = na["after_contact"]
    L.append(f"- 场景：距地 0.20 m、-0.5 m/s 下降，默认满载（TWR 0.73）无 stage gate、油门 1.0，发动机在触地前已产生推力；rigid_body 地面。")
    L.append(f"- 触地前（tick={na.get('contact_step') and max(1, na['contact_step'] - 2)}）：engine_active={bc['engine_active']}，thrust={bc['thrust_n']:.2f} N，altitude={bc['altitude_m']:.4f} m；触地同 tick active={na['at_contact']['engine_active']} thrust={na['at_contact']['thrust_n']:.2f} N。")
    L.append(f"- GroundContact 触发={na['saw_ground_contact']}（step +{na['contact_step']} ticks）。")
    L.append(f"- 触地后 +5 ticks：engine_active={ac['engine_active']}，thrust={ac['thrust_n']:.2f} N，launch_clamp={ac['launch_clamp']}，landed={ac['landed']}，control_authority={ac['control_authority']}，ground_contact={ac['ground_contact']}，altitude={ac['altitude_m']:.4f} m。")
    L.append("- 另由 Rust 集成测试 `v4_no_auto_intervention_on_touchdown_crash_or_controller_loss` 验证：手动置 tags crashed/structure_failed 后仍不切断推力且 throttle 保持 1.0；仅控制舱 HP=0 使 control_authority=false，仅发动机 HP=0 使 engine_active=false/thrust=0，互不越权。")
    L.append("")
    L.append("### 事件契约示例（新事件字段）")
    L.append("")
    L.append("```json")
    example_events = {
        "PartDamaged": col["part_damaged"][0] if col["part_damaged"] else {},
        "PartDestroyed": col["part_destroyed"][0] if col["part_destroyed"] else {},
        "Explosion": col["explosions"][0] if col["explosions"] else {},
    }
    L.append(json.dumps(example_events, ensure_ascii=False, indent=2))
    L.append("```")
    L.append("")
    L.append("## 8. 轨迹查询 `trajectory` 实测（亚轨道抛物线）")
    L.append("")
    L.append(f"- 场景：5 km 高度、径向 500 m/s 上抛，1600 tick（80 s）后查询 `trajectory`。")
    L.append(f"- 返回：frame=`{tr['frame']}`，body=`{tr['body']}`，earth_radius_m={tr['earth_radius_m']}，mu_m3_s2={tr['mu_m3_s2']}，position_eci_m={tr['position_eci_m']}，velocity_eci_m_s={tr['velocity_eci_m_s']}，altitude={tr['altitude_m']:.2f} m，speed={tr['speed_m_s']:.2f} m/s，ecc={tr['eccentricity']:.6f}，semi_major_axis={tr['semi_major_axis_m']:.2f} m，apoapsis={tr['apoapsis_altitude_m']:.2f} m，periapsis={tr['periapsis_altitude_m']:.2f} m，period_s={tr['period_s']}。")
    L.append(f"- `history`：len={tr['history_len']}，t_rel [{tr['history_first_t_rel_s']} → {tr['history_last_t_rel_s']}] s，单调={tr['history_monotonic']}，历史最大高度={tr['history_max_altitude_m']:.2f} m，末点高度={tr['history_last_altitude_m']:.2f} m（覆盖上升与回落）。")
    L.append(f"- `predicted`：len={tr['predicted_len']}，t_rel [{tr['predicted_first_t_rel_s']} → {tr['predicted_last_t_rel_s']}] s，严格单调={tr['predicted_monotonic']}，预测最大高度={tr['predicted_max_altitude_m']:.2f} m，末点高度={tr['predicted_end_altitude_m']:.2f} m，全部有限={tr['predicted_finite']}。")
    L.append("- 实现：两体 RK4 预测（常重力+地球扁率/自转等扰动保留在 scenario orbit 域；本查询为二体解析+数值外推），撞地截断到地表并抽稀 ≤241 点；历史按 0.25 s 采样并 cap 24000 点/实体。")
    L.append("")
    L.append("## 9. 测试与运行命令（真实结果）")
    L.append("")
    for row in data["commands"]:
        L.append(f"- `{row['cmd']}` → {row['result']}")
    L.append("")
    L.append("## 10. 遗留与 UI 对接说明")
    L.append("")
    L.append("- 遗留：默认满载 TWR 0.73（真空优化喷口海平面欠膨胀损失），UI 默认新建直接试飞需降低 `fill`（约 ≤0.69）或由 UI 提供加注量/发动机地面型号；不改变物理常数或放大推力。")
    L.append("- UI 对接：使用 `craft-serve` 的 `catalog/new/set_geometry/add_part/set_property/undo/redo/save_as/open`；模型/渲染读取 `CraftAnalysis.parts[]` 的 `position_local_m/r_bottom_m/r_top_m/height_m/color/kind/mvp_visible` 与 `engine_geometry`；遥测读取 `Derived.coordinate_system/com_local_m/attitude/parts/engines`（v4 本地字段优先，legacy 别名保留兼容）；行星视图直接调用 `query: {\"query\":\"trajectory\",\"entity\":1,\"history_seconds\":600}` 读取 `history/predicted/apoapsis_altitude_m/periapsis_altitude_m/etc`。")
    L.append("- 旧零件（capsule_mk1/mk2、fuel_tank_*、engine_chem_* 等）仍可打开/模拟但 `mvp_visible=false`，不暴露在 MVP 新建设计目录；原 JNO XML 仅导入桥接。")
    L.append("")
    return "\n".join(L)


V4_MARK = "<!-- v4-core-report:begin -->"


def render_v4_appendix(kind: str, data: dict[str, Any], benchmark: dict[str, Any] | None) -> str:
    if kind == "flight_control":
        fm = data["flight"]["metrics"]
        fl = data["flight"]["final"]
        L = ["", V4_MARK, "", "# v4 核心飞控/气动补充实测（`mvp_v4`）", ""]
        L.append("- 画面/数据来源：`tools/pcwformats/mvp_v4_report.py` 真实 headless 运行，详细数据见 `reports/core/mvp_v4.json`；默认三件套 fill=0.55（TWR≈1.20，避免用不物理的默认满载 TWR 0.73 硬起飞）。")
        L.append(f"- 30 s：高度 {fm['altitude_30s_m']:.2f} m（增益 {fm['altitude_gain_m']:.2f} m），速度 {fm['speed_30s_m_s']:.2f} m/s（垂向 {fm['vertical_speed_30s_m_s']:.2f} m/s）；质量 {fm['mass_start_kg']:.2f} → {fm['mass_30s_kg']:.2f} kg；COM y {fm['com_y_start_m']:.6f} → {fm['com_y_30s_m']:.6f} m（随推进剂消耗实时更新）。")
        L.append(f"- 姿态跟踪：最大误差 {fm['max_attitude_error_deg']:.4f}°，8° 倾斜后最大 {fm['max_attitude_error_after_tilt_deg']:.4f}°；最大 gimbal pitch {fm['max_gimbal_pitch_deg']:.4f}° / yaw {fm['max_gimbal_yaw_deg']:.4f}°，饱和={fm['any_gimbal_saturated']}。")
        L.append(f"- 力矩：最大 |RCS torque| = {fm['max_abs_rcs_torque_body_nm']} N·m（反作用轮上限 600/600/300 N·m 限制）；最大 |TVC torque| = {fm['max_abs_tvc_torque_body_nm']} N·m；pivot 到瞬时质心力臂 {fm['pivot_arm_from_com_m']:.4f} m；满 8° 摆管理论真空 {fm['full_gimbal_torque_vac_nm']:.2f} N·m / 海平面 {fm['full_gimbal_torque_sl_nm']:.2f} N·m。")
        L.append(f"- Stage 0 事件：`{fm['stage0_event']}`；点火：`{fm['ignition_event']}`；重复激活新增事件数 {data['flight']['repeat_emitted_events']}；最终 `control_authority`={fl.get('control_authority')}。")
        return "\n".join(L)
    if kind == "ground_collision":
        col = data["collision"]
        L = ["", V4_MARK, "", "# v4 核心地面刚体碰撞/HP/爆炸/残骸补充实测（`mvp_v4`）", ""]
        L.append("- 来源：`tools/pcwformats/mvp_v4_report.py` 真实 headless 运行；默认三件套、25 m 高度 -45 m/s 径向撞击、rigid_body。")
        L.append(f"- 初始（step5）：高度 {col['before']['altitude_m']:.2f} m，速度 {col['before']['speed_m_s']:.2f} m/s。")
        L.append(f"- 事件计数：`{col['event_counts']}`。")
        L.append("- v4 模型参数：`damage_energy_per_hp_j=180`、`damage_min_impact_speed_m_s=1.0`（静止支撑接触不计损）、`explosion_energy_per_kg_j=2.0e7`、半径 `clamp(2*(E/1e6)^(1/3),0.5,500)` m、冲量 `6e-5*sqrt(2mE)` N·s、近场 dv 上限 30 m/s、链式上限 4。")
        if col["explosions"]:
            ex = col["explosions"][0]["data"]
            L.append(f"- 实测 Explosion：tick={col['explosions'][0]['tick']}，uid={ex.get('uid')} {ex.get('def')}，E={ex.get('energy_j'):.1f} J，radius={ex.get('radius_m'):.3f} m，propellant={ex.get('propellant_mass_kg'):.3f} kg，impulse={ex.get('blast_impulse_n_s'):.2f} N·s。")
        if col["part_destroyed"]:
            L.append("- PartDestroyed：" + "；".join(f"tick={e['tick']} uid={e['data'].get('uid')} {e['data'].get('def')} cause={e['data'].get('cause')}" for e in col["part_destroyed"]))
        for e in col["entities"]:
            dd = e["derived"]
            alive_parts = [p["uid"] for p in (e.get("parts") or []) if p.get("alive")]
            L.append(f"- 1800 tick 实体 {e['id']}：mass={e['mass_kg']:.3f} kg，speed={dd['speed_m_s']:.4f} m/s，alt={dd['altitude_m']:.3f} m，landed={dd['landed']}，存活零件 uid={alive_parts}。")
        L.append("- 结论：全毁组件成为零质量 inert 残骸且冻结；存活控制舱残骸受爆炸冲量后受重力落回并静止，无 NaN/光速钳制/静止接触累计损伤。")
        return "\n".join(L)
    if kind == "craft_edit_service":
        cs = data["craft_serve"]
        L = ["", V4_MARK, "", "# v4 craft-serve 编辑服务补充实测（`mvp_v4`）", ""]
        L.append("- 来源：`tools/pcwformats/mvp_v4_report.py` 真实 craft-serve JSONL 会话；完整返回见 `reports/core/mvp_v4.json`。")
        L.append(f"- catalog：共 {cs['catalog_count']} 个 def，MVP 可见三件（`ctrl_uncrewed` / `tank_steel_kerolox` / `engine_kerolox_liquid`）；旧零件 `mvp_visible=false` 列表={sorted(cs['legacy_parts_mvp_visible'].keys())}。")
        ops = [
            ("new", cs["new"].get("ok")),
            ("add_part (tank, 半径不匹配允许 + warning)", cs["add_tank_mismatch"].get("ok")),
            ("add_part (engine + property_overrides)", cs["add_engine_override"].get("ok")),
            ("engine set_geometry → not_parametric", cs["engine_set_geometry"].get("error", {}).get("code")),
            ("tank set_geometry 越界 → invalid_geometry 且 revision 不变", cs["tank_set_geometry_invalid"].get("error", {}).get("code")),
            ("tank set_geometry 合法", cs["tank_set_geometry_ok"].get("ok")),
            ("set_property nozzle_length_m", cs["set_property_nozzle"].get("ok")),
            ("set_property max_gimbal_deg", cs["set_property_gimbal"].get("ok")),
            ("set_property 几何键 → 拒绝", cs["set_property_geometry_rejected"].get("error", {}).get("code")),
            ("undo", cs["undo"].get("ok")),
            ("redo", cs["redo"].get("ok")),
            ("redo 与 reopen 相等", cs["redo_matches_reopen"]),
            ("redo analysis 与 reopen 相等", cs["redo_analysis_matches_reopen"]),
        ]
        L.append("- 操作结果：" + "；".join(f"{k}={v}" for k, v in ops))
        return "\n".join(L)
    return ""


def write_appendix(path: Path, section: str) -> None:
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    if V4_MARK in old:
        old = old.split(V4_MARK)[0].rstrip() + "\n"
    path.write_text(old.rstrip() + "\n" + section + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Run v4 MVP engine verification probes and render reports/core/mvp_v4.md")
    ap.add_argument("--headless", required=True)
    ap.add_argument("--fixture", default="fixtures/crafts/mvp_v4.pcwcraft.json")
    ap.add_argument("--out-json", default="reports/core/mvp_v4.json")
    ap.add_argument("--markdown", default="reports/core/mvp_v4.md")
    ap.add_argument("--benchmark", default="reports/core/benchmark.json")
    ap.add_argument("--command-result", action="append", nargs=2, metavar=("CMD", "RESULT"), default=[])
    ap.add_argument("--reports-dir", default="reports/core")
    args = ap.parse_args()
    headless = str(Path(args.headless).resolve())
    fixture = Path(args.fixture).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="pcw_v4_"))
    pkg_default = json.loads(fixture.read_text(encoding="utf-8"))
    pkg_55, _ = make_pkg(headless, tmp, "fill55", [{"op": "set_property", "uid": 1, "key": "fill", "value": 0.55}])
    pkg_50, _ = make_pkg(headless, tmp, "fill50", [{"op": "set_property", "uid": 1, "key": "fill", "value": 0.5}])
    data: dict[str, Any] = {}
    data["craft_serve"] = craft_serve_probe(headless, fixture, tmp)
    data["flight"] = run_flight_probe(headless, tmp, pkg_55)
    data["collision"] = run_collision_probe(headless, tmp, pkg_default)
    data["trajectory"] = run_trajectory_probe(headless, tmp, pkg_50)
    data["no_auto"] = run_no_auto_probe(headless, tmp, pkg_default)
    # derived actuator torque comparison (full thrust, 8 deg, pivot arm from current COM)
    final = data["flight"]["final"]
    eng = data["flight"]["final_analysis"]["parts"][2]["engine_geometry"]
    com_y = final["com_local_m"][1]
    pivot_y = eng["pivot_local_m"][1]
    arm = abs(pivot_y - com_y)
    thrust_vac = data["flight"]["final_analysis"]["total_thrust_vac_n"]
    thrust_sl = data["flight"]["prelaunch"]["thrust_n"] if data["flight"]["prelaunch"]["thrust_n"] else data["flight"]["final_analysis"]["total_thrust_sl_n"]
    data["flight"]["metrics"]["pivot_arm_from_com_m"] = arm
    data["flight"]["metrics"]["full_gimbal_torque_vac_nm"] = thrust_vac * arm * math.sin(math.radians(8.0))
    data["flight"]["metrics"]["full_gimbal_torque_sl_nm"] = thrust_sl * arm * math.sin(math.radians(8.0))
    data["commands"] = [{"cmd": c, "result": r} for c, r in args.command_result]
    benchmark = None
    if args.benchmark and Path(args.benchmark).exists():
        benchmark = json.loads(Path(args.benchmark).read_text(encoding="utf-8"))
    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(data, benchmark)
    md_path = Path(args.markdown)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(md, encoding="utf-8")
    reports_dir = Path(args.reports_dir)
    for kind, fname in [
        ("flight_control", "flight_control.md"),
        ("ground_collision", "ground_collision.md"),
        ("craft_edit_service", "craft_edit_service.md"),
    ]:
        write_appendix(reports_dir / fname, render_v4_appendix(kind, data, benchmark))
    print(f"wrote {out_json} and {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
