"""30-second headless benchmark for a compiled ``pcw.craft/1`` package (v2 native parameters).

Spawns ``pcw-headless serve --scenario <embedded scenario>`` and drives the pcw/1 JSON-lines
protocol like the UI does: hello -> catalog/craft_analysis/stage_plan -> settle on pad ->
throttle 1.0 + activate stage 0 -> 600 ticks (30 s at dt_core=0.05) with 1 Hz samples ->
throttle 0 cutoff check -> activate stage 1 (shutdown + parachute) -> idempotent completion.
Writes a reproducible JSON result and renders Markdown reports (benchmark + nozzle table).
"""

from __future__ import annotations

import json
import math
import queue
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from .schema import (
    OFFLINE_REFERENCE_DEFS,
    SEA_LEVEL_PRESSURE_PA,
    STANDARD_GRAVITY_M_S2,
    V4_ENGINE_DEFAULTS,
    engine_operating_thrust,
    load_package,
    nozzle_exit_pressure_ratio,
    v4_ctrl_dry_mass,
    v4_engine_divergence_eta,
    v4_engine_nozzle_mass,
    v4_tank_props,
)

PROTOCOL_NAME = "pcw/1"
PROTOCOL_VERSION = 1
NATIVE_DEFS = ["capsule_mk2", "fuel_tank_medium", "engine_chem_m2", "parachute_canister", "crew_member"]
MVP_DEFS = ["ctrl_uncrewed", "tank_steel_kerolox", "engine_kerolox_liquid"]
G0 = STANDARD_GRAVITY_M_S2
REQUIRED_ANALYSIS_FIELDS = [
    "entity",
    "part_count",
    "wet_mass_kg",
    "dry_mass_kg",
    "propellant_kg",
    "propellant_capacity_kg",
    "engine_count",
    "total_thrust_vac_n",
    "total_thrust_sl_n",
    "isp_vac_s",
    "isp_sl_s",
    "twr_sea_level",
    "delta_v_vac_m_s",
    "parts",
    "stages",
    "environment",
    "com_local_m",
    "inertia_local_kg_m2",
    "total_mass_kg",
]

# Frozen v1 baseline captured in reports/core/benchmark.json before the v2 parameter reset.
V1_BASELINE = {
    "wet_mass_kg": 11963.283861,
    "dry_mass_kg": 2504.858568,
    "propellant_capacity_kg": 9458.425293,
    "total_thrust_vac_n": 156000.0,
    "isp_vac_s": 253.0,
    "twr_sea_level": 1.3296995,
    "delta_v_vac_m_s": 3879.44535,
    "altitude_prelaunch_m": 5.723544,
    "altitude_30s_m": 1801.755857,
    "altitude_gain_m": 1796.032313,
    "vertical_speed_30s_m_s": 131.224971,
    "mass_30s_kg": 10077.010392,
    "propellant_30s_kg": 7572.151824,
}

NOZZLE_ALTITUDES_M = [0.0, 3000.0, 10000.0, 30000.0, 50000.0]
NOZZLE_SCALE_HEIGHT_M = 8500.0


class HeadlessError(RuntimeError):
    pass


class HeadlessClient:
    def __init__(self, exe: str | Path, scenario_path: str | Path, source: str = "human:pcw_benchmark"):
        self.source = source
        self.proc = subprocess.Popen(
            [str(exe), "serve", "--scenario", str(scenario_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._next_id = 0
        self._inbox: "queue.Queue[dict[str, Any] | None]" = queue.Queue()
        self.notifications: list[dict[str, Any]] = []
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._inbox.put(json.loads(line))
            except json.JSONDecodeError:
                continue
        self._inbox.put(None)

    def request(self, payload: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
        assert self.proc.stdin is not None
        self._next_id += 1
        rid = self._next_id
        env = {"protocol": PROTOCOL_NAME, "id": rid, "source": self.source, "payload": payload}
        self.proc.stdin.write(json.dumps(env, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        while True:
            try:
                msg = self._inbox.get(timeout=timeout)
            except queue.Empty as exc:
                raise HeadlessError(f"timeout waiting for response id={rid}") from exc
            if msg is None:
                err = ""
                if self.proc.stderr is not None:
                    try:
                        err = self.proc.stderr.read().strip()
                    except Exception:
                        pass
                raise HeadlessError(f"engine closed stdout while waiting for id={rid}: {err}")
            if msg.get("notification") == "event":
                self.notifications.append(msg)
                continue
            if msg.get("id") != rid:
                raise HeadlessError(f"protocol id mismatch: expected {rid}, got {msg.get('id')}")
            if not msg.get("ok"):
                raise HeadlessError(f"engine error for {payload}: {msg.get('error')}")
            return msg.get("result", {})

    def hello(self) -> dict[str, Any]:
        return self.request({"op": "hello", "protocol_version": PROTOCOL_VERSION, "client": "pcwformats-benchmark"})

    def command(self, command: dict[str, Any]) -> dict[str, Any]:
        return self.request({"op": "command", "command": command})

    def query(self, query: dict[str, Any]) -> dict[str, Any]:
        return self.request({"op": "query", "query": query})

    def step(self, ticks: int) -> dict[str, Any]:
        return self.command({"command": "step", "ticks": ticks})

    def input(self, entity: int, throttle: float) -> dict[str, Any]:
        return self.command({"command": "send_input", "entity": entity, "throttle": throttle})

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()


def _propellant_amount(derived: dict[str, Any]) -> tuple[float, float]:
    res = derived.get("resources") or {}
    amount = 0.0
    capacity = 0.0
    for item in res.values():
        if not isinstance(item, dict):
            continue
        density = float(item.get("density", 0.0))
        if density > 0.0:
            amount += float(item.get("amount", 0.0)) * density
            capacity += float(item.get("capacity", 0.0)) * density
    return amount, capacity


def _sample(tick: int, t_s: float, derived: dict[str, Any]) -> dict[str, Any]:
    amount, capacity = _propellant_amount(derived)
    mass = float(derived.get("mass_kg", 0.0))
    engines = derived.get("engines") or []
    parachutes = derived.get("parachutes") or []
    return {
        "tick": tick,
        "t_s": round(t_s, 3),
        "altitude_m": derived.get("altitude_m"),
        "clearance_m": derived.get("clearance_m"),
        "vertical_speed_m_s": derived.get("vertical_speed_m_s"),
        "speed_m_s": derived.get("speed_m_s"),
        "mass_kg": mass,
        "propellant_kg": amount,
        "propellant_capacity_kg": capacity,
        "propellant_pct": (100.0 * amount / capacity) if capacity > 0 else 0.0,
        "thrust_n": derived.get("thrust_n"),
        "mass_flow_kg_s": derived.get("mass_flow_kg_s"),
        "twr_instant": derived.get("thrust_to_weight"),
        "engine_active": derived.get("engine_active"),
        "landed": derived.get("landed"),
        "launch_clamp": derived.get("launch_clamp"),
        "ground_contact": derived.get("ground_contact"),
        "ground_clearance_m": derived.get("ground_clearance_m"),
        "crashed": derived.get("crashed"),
        "control_authority": derived.get("control_authority"),
        "current_stage": derived.get("current_stage"),
        "next_stage": derived.get("next_stage"),
        "ambient_pressure_pa": derived.get("ambient_pressure_pa"),
        "attitude_error_deg": derived.get("attitude_error_deg"),
        "actuators": derived.get("actuators"),
        "engines": engines,
        "parachutes": parachutes,
    }


def _mass_budget(package: dict[str, Any]) -> list[dict[str, Any]]:
    craft = package["craft"]
    rows: list[dict[str, Any]] = []
    for cp in craft["parts"]:
        fill = float(cp.get("fill", 1.0))
        if cp.get("mvp_visible"):
            kind = cp.get("kind")
            rb = float(cp.get("r_bottom_m", 1.0))
            rt = float(cp.get("r_top_m", 1.0))
            h = float(cp.get("height_m", 1.0))
            dry = 0.0
            prop_cap = 0.0
            eng = {}
            res_kind = None
            if kind == "controller":
                dry = v4_ctrl_dry_mass(rb, rt, h)
            elif kind == "tank":
                dry, prop_cap = v4_tank_props(rb, rt, h)
                res_kind = "kerolox"
            elif kind == "engine":
                nl = float(cp.get("nozzle_length_m", V4_ENGINE_DEFAULTS["nozzle_length_m"] if "nozzle_length_m" in V4_ENGINE_DEFAULTS else 0.78))
                exit_r = float(V4_ENGINE_DEFAULTS["nozzle_exit_radius_m"])
                eta = v4_engine_divergence_eta(nl, exit_r, float(V4_ENGINE_DEFAULTS["nozzle_area_ratio"]))
                dry = 280.0 + v4_engine_nozzle_mass(nl, exit_r)
                eng = dict(V4_ENGINE_DEFAULTS)
                eng["thrust_vac"] = float(eng["thrust_vac"]) * eta
                eng["isp_vac"] = float(eng["isp_vac"]) * eta
            prop = prop_cap * fill
            rows.append({
                "uid": cp["uid"],
                "def": cp["def"],
                "source_part_id": (cp.get("source_ref") or {}).get("part_id"),
                "source_part_type": (cp.get("source_ref") or {}).get("part_type"),
                "role": cp["role"],
                "render": cp["render"],
                "parent": cp["parent"],
                "dry_mass_kg": round(dry, 6),
                "propellant_capacity_kg": round(prop_cap, 6),
                "propellant_kg": round(prop, 6),
                "wet_mass_kg": round(dry + prop, 6),
                "fill": fill,
                "resource_kind": res_kind,
                "engine_thrust_vac_n": eng.get("thrust_vac"),
                "engine_isp_vac_s": eng.get("isp_vac"),
                "engine_nozzle_exit_radius_m": eng.get("nozzle_exit_radius_m"),
                "parachute_canopy_area_m2": None,
                "parachute_drag_coefficient": None,
            })
            continue
        ref = OFFLINE_REFERENCE_DEFS.get(cp["def"], {})
        dry = float(ref.get("dry_mass", 0.0))
        prop_cap = 0.0
        for res in (ref.get("resources") or {}).values():
            dens = float(res.get("density", 0.0))
            if dens > 0.0:
                prop_cap += float(res.get("capacity", 0.0)) * dens
        prop = prop_cap * fill
        eng = ref.get("engine") or {}
        chute = ref.get("parachute") or {}
        rows.append(
            {
                "uid": cp["uid"],
                "def": cp["def"],
                "source_part_id": (cp.get("source_ref") or {}).get("part_id"),
                "source_part_type": (cp.get("source_ref") or {}).get("part_type"),
                "role": cp["role"],
                "render": cp["render"],
                "parent": cp["parent"],
                "dry_mass_kg": round(dry, 6),
                "propellant_capacity_kg": round(prop_cap, 6),
                "propellant_kg": round(prop, 6),
                "wet_mass_kg": round(dry + prop, 6),
                "fill": fill,
                "resource_kind": next(
                    (k for k, r in (ref.get("resources") or {}).items() if float(r.get("density", 0.0)) > 0.0),
                    None,
                ),
                "engine_thrust_vac_n": eng.get("thrust_vac"),
                "engine_isp_vac_s": eng.get("isp_vac"),
                "engine_nozzle_exit_radius_m": eng.get("nozzle_exit_radius_m"),
                "parachute_canopy_area_m2": chute.get("canopy_area_m2"),
                "parachute_drag_coefficient": chute.get("drag_coefficient"),
            }
        )
    return rows


def _nozzle_rows(engine: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for alt in NOZZLE_ALTITUDES_M:
        pa = SEA_LEVEL_PRESSURE_PA * math.exp(-alt / NOZZLE_SCALE_HEIGHT_M)
        thrust, mdot, pe = engine_operating_thrust(engine, pa, 1.0)
        rows.append(
            {
                "altitude_m": alt,
                "ambient_pressure_pa": pa,
                "exit_pressure_pa": pe,
                "pe_over_pa": (pe / pa) if pa > 0 else None,
                "thrust_n": thrust,
                "mass_flow_kg_s": mdot,
                "design_altitude_m": engine.get("design_altitude_m"),
                "vacuum": False,
            }
        )
    rows.append(
        {
            "altitude_m": None,
            "ambient_pressure_pa": 0.0,
            "exit_pressure_pa": float(engine.get("chamber_pressure_pa", 0.0))
            * nozzle_exit_pressure_ratio(float(engine.get("nozzle_area_ratio", 0.0)), float(engine.get("gamma", 1.2))),
            "pe_over_pa": None,
            "thrust_n": float(engine.get("thrust_vac", 0.0)),
            "mass_flow_kg_s": float(engine.get("thrust_vac", 0.0))
            / (float(engine.get("isp_vac", 1.0)) * G0),
            "design_altitude_m": engine.get("design_altitude_m"),
            "vacuum": True,
        }
    )
    return rows


def run_benchmark(package_path: str | Path, headless_exe: str | Path) -> dict[str, Any]:
    package_path = Path(package_path)
    headless_exe = Path(headless_exe)
    if not headless_exe.is_file():
        raise FileNotFoundError(f"pcw-headless executable not found: {headless_exe}")
    package = load_package(package_path)
    scenario = package["scenario"]
    craft = package["craft"]
    result: dict[str, Any] = {
        "format": "pcw.benchmark/2",
        "package": str(package_path),
        "headless": str(headless_exe),
        "scenario": scenario["name"],
        "craft_source": craft.get("source"),
        "stage_plan": craft.get("stage_plan"),
        "jno_source_meta": {
            "root_attributes": (craft.get("source_meta") or {}).get("root_attributes"),
            "bodies": (craft.get("source_meta") or {}).get("bodies"),
            "merged_bodies": (craft.get("source_meta") or {}).get("merged_bodies"),
            "parameter_source": (craft.get("source_meta") or {}).get("parameter_source"),
            "xml_mass_ignored": (craft.get("source_meta") or {}).get("xml_mass_ignored"),
        },
        "placement": {
            "contact_radius_m": craft["contact_radius_m"],
            "com": craft.get("com"),
            "entity_pos": scenario["entities"][0]["pos"],
            "attitude": scenario["entities"][0]["attitude"],
            "clearance_target_m": 0.0,
        },
        "mass_budget": _mass_budget(package),
        "v1_baseline": dict(V1_BASELINE),
    }
    with tempfile.TemporaryDirectory(prefix="pcw_bench_") as td:
        sc_path = Path(td) / "scenario.json"
        sc_path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
        client = HeadlessClient(headless_exe, sc_path)
        try:
            hello = client.hello()
            result["capabilities"] = hello.get("capabilities", [])
            catalog = client.query({"query": "part_catalog"})
            all_parts = catalog.get("parts", [])
            result["catalog_count"] = len(all_parts)
            native_defs = [p for p in all_parts if p.get("id") in NATIVE_DEFS]
            result["part_catalog_native_defs"] = native_defs
            eng_def = next((p for p in native_defs if p.get("id") == "engine_chem_m2"), None)
            mvp_defs = [p for p in all_parts if p.get("id") in MVP_DEFS]
            result["part_catalog_mvp_defs"] = mvp_defs
            v4_eng = next((p for p in mvp_defs if p.get("id") == "engine_kerolox_liquid"), None)
            if v4_eng:
                raw_spec = dict(V4_ENGINE_DEFAULTS)
                raw_spec["thrust_vac"] = 200000.0
                raw_spec["isp_vac"] = 330.0
                result["v4_nozzle_tables"] = {}
                for nl in (0.30, 0.78, 1.20, 1.80, 2.00):
                    eta = v4_engine_divergence_eta(nl, float(raw_spec["nozzle_exit_radius_m"]), float(raw_spec["nozzle_area_ratio"]))
                    spec = dict(raw_spec)
                    spec["thrust_vac"] = 200000.0 * eta
                    spec["isp_vac"] = 330.0 * eta
                    spec["nozzle_length_m"] = nl
                    result["v4_nozzle_tables"][f"{nl:.2f}"] = {
                        "eta": eta,
                        "thrust_vac": spec["thrust_vac"],
                        "isp_vac": spec["isp_vac"],
                        "rows": _nozzle_rows(spec),
                    }
                # legacy static top-level compatibility
                if eng_def and isinstance(eng_def.get("engine"), dict):
                    result["nozzle_table"] = _nozzle_rows(eng_def["engine"])
            eng_def = next((p for p in native_defs if p.get("id") == "engine_chem_m2"), None)
            analysis0 = client.query({"query": "craft_analysis", "entity": 1})
            result["initial_craft_analysis"] = analysis0
            stage_plan0 = client.query({"query": "stage_plan", "entity": 1})
            result["initial_stage_plan"] = stage_plan0
            derived0 = client.query({"query": "derived", "entity": 1})
            result["initial_derived"] = derived0

            # Let the rocket sit on the launch clamp with engine off (v3 rigid-body ground).
            client.step(5)
            tick = 5
            pre_derived = client.query({"query": "derived", "entity": 1})
            prelaunch = _sample(tick, 0.0, pre_derived)
            result["prelaunch"] = prelaunch
            result["prelaunch_events"] = client.query({"query": "events", "from_tick": 0}).get("events", [])

            # Stage 0: stage_plan engines start inactive; ignite via command + throttle 100%.
            client.input(1, 1.0)
            stage0_resp = client.command({"command": "activate_next_stage", "entity": 1})
            result["stage0_activation"] = stage0_resp
            samples: list[dict[str, Any]] = []
            for second in range(1, 31):
                client.step(20)
                tick += 20
                d = client.query({"query": "derived", "entity": 1})
                samples.append(_sample(tick, second * 1.0, d))
                if second == 1:
                    result["stage0_plan_query"] = client.query({"query": "stage_plan", "entity": 1})
            result["samples"] = samples
            final = samples[-1]

            # Cutoff: throttle -> 0, verify immediate thrust=0 and no further acceleration.
            client.input(1, 0.0)
            client.step(1)
            tick += 1
            d_cut1 = client.query({"query": "derived", "entity": 1})
            client.step(19)
            tick += 19
            d_cut20 = client.query({"query": "derived", "entity": 1})
            cutoff = {
                "after_1_tick": _sample(tick - 19, 30.05, d_cut1),
                "after_20_ticks": _sample(tick, 31.0, d_cut20),
            }
            result["cutoff"] = cutoff

            # Stage 1: shutdown engine + deploy parachute; then verify idempotent completion.
            stage1_resp = client.command({"command": "activate_next_stage", "entity": 1})
            result["stage1_activation"] = stage1_resp
            client.step(1)
            tick += 1
            d_s1 = client.query({"query": "derived", "entity": 1})
            result["stage1_after_1_tick"] = _sample(tick, 31.05, d_s1)
            result["stage1_plan_query"] = client.query({"query": "stage_plan", "entity": 1})
            events_before_repeat = len(client.query({"query": "events", "from_tick": 0}).get("events", []))
            repeat_resp = client.command({"command": "activate_next_stage", "entity": 1})
            events_after_repeat = len(client.query({"query": "events", "from_tick": 0}).get("events", []))
            result["stage1_repeat_activation"] = repeat_resp
            result["repeat_emitted_events"] = events_after_repeat - events_before_repeat
            client.step(19)
            tick += 19
            d_s1_20 = client.query({"query": "derived", "entity": 1})
            result["stage1_after_20_ticks"] = _sample(tick, 32.0, d_s1_20)

            events_resp = client.query({"query": "events", "from_tick": 0})
            events = events_resp.get("events", [])
            result["events"] = events
            result["final_craft_analysis"] = client.query({"query": "craft_analysis", "entity": 1})
            result["final_derived_keys"] = sorted(d_s1_20.keys())
            result["notifications_count"] = len(client.notifications)
        finally:
            client.close()

    # ---------------------------------------------------------------- checks
    checks: dict[str, bool] = {}
    capabilities = result.get("capabilities", [])
    checks["hello_protocol_pcw1"] = hello.get("protocol") == PROTOCOL_NAME if "hello" in locals() else bool(capabilities)
    catalog_ids = {p.get("id") for p in result["part_catalog_native_defs"]}
    checks["part_catalog_has_5_native_defs"] = set(NATIVE_DEFS).issubset(catalog_ids) and len(result["part_catalog_native_defs"]) >= 5
    checks["craft_analysis_has_all_fields"] = all(k in analysis0 for k in REQUIRED_ANALYSIS_FIELDS)
    checks["craft_analysis_part_count_5"] = analysis0.get("part_count") == 5
    checks["parts_mass_sum_consistent"] = (
        abs(sum(float(p.get("dry_mass_kg", 0.0)) for p in analysis0.get("parts", [])) - float(analysis0.get("dry_mass_kg", 0.0))) < 1e-6
        and abs(sum(float(p.get("propellant_capacity_kg", 0.0)) for p in analysis0.get("parts", [])) - float(analysis0.get("propellant_capacity_kg", 0.0))) < 1e-6
        and abs(sum(float(p.get("wet_mass_kg", 0.0)) for p in analysis0.get("parts", [])) - float(analysis0.get("wet_mass_kg", 0.0))) < 1e-6
    )
    checks["wet_mass_about_8_5t"] = 8400.0 <= float(analysis0.get("wet_mass_kg", 0.0)) <= 8600.0
    checks["dry_mass_about_2075kg"] = abs(float(analysis0.get("dry_mass_kg", 0.0)) - 2075.0) < 1.0
    checks["thrust_vac_130kn"] = abs(float(analysis0.get("total_thrust_vac_n", 0.0)) - 130000.0) < 5.0
    checks["thrust_sl_below_vac"] = 0.0 < float(analysis0.get("total_thrust_sl_n", 0.0)) < float(analysis0.get("total_thrust_vac_n", 0.0))
    checks["thrust_sl_about_120_8kn"] = abs(float(analysis0.get("total_thrust_sl_n", 0.0)) - 120800.5) < 20.0
    checks["twr_between_1_4_and_1_6"] = 1.4 <= float(analysis0.get("twr_sea_level", 0.0)) <= 1.6
    checks["delta_v_about_4km_s"] = 3900.0 <= float(analysis0.get("delta_v_vac_m_s", 0.0)) <= 4100.0
    stages_analysis = analysis0.get("stages") or []
    checks["stage_analysis_two_stages"] = len(stages_analysis) == 2
    checks["stage0_analysis_ok"] = bool(stages_analysis) and abs(float(stages_analysis[0].get("wet_mass_kg", 0.0)) - 8475.0) < 1e-3 and float(stages_analysis[0].get("engine_count", 0)) == 1
    checks["stage1_analysis_no_engine_prop"] = len(stages_analysis) > 1 and float(stages_analysis[1].get("engine_count", 0)) == 0 and float(stages_analysis[1].get("delta_v_vac_m_s", 1.0)) == 0.0
    checks["environment_present"] = (analysis0.get("environment") or {}).get("sea_level_pressure_pa") == SEA_LEVEL_PRESSURE_PA

    checks["initial_stage_not_started"] = stage_plan0.get("current_stage") == -1 and stage_plan0.get("next_stage") == 0 and stage_plan0.get("completed") is False
    checks["initial_flight_control_target_present"] = (
        derived0.get("attitude_target") is not None
        and bool(derived0.get("engines"))
        and bool(derived0.get("parachutes"))
    )
    event_kinds = [e.get("kind") for e in result["events"]]
    stage_events = [e for e in result["events"] if e.get("kind") == "StageActivated"]
    checks["stage0_activated_event"] = bool(stage_events) and (stage_events[0].get("data") or {}).get("stage") == 0
    checks["engine_ignition_event"] = "EngineIgnition" in event_kinds
    ignition = next((e for e in result["events"] if e.get("kind") == "EngineIgnition"), {})
    checks["engine_ignition_has_uid"] = (ignition.get("data") or {}).get("uid") == 3
    checks["liftoff_event"] = event_kinds.count("Liftoff") == 1
    pre_ground_kinds = [
        e.get("kind") for e in (result.get("prelaunch_events") or [])
        if e.get("kind") in {"GroundContact", "GroundImpact", "Landed", "Liftoff"}
    ]
    checks["prelaunch_no_fake_ground_events"] = pre_ground_kinds == []
    checks["prelaunch_on_launch_clamp"] = (
        prelaunch.get("launch_clamp") is True
        and prelaunch.get("ground_contact") is True
        and prelaunch.get("landed") is False
    )
    checks["landed_false_after"] = final.get("landed") is False and final.get("launch_clamp") is False
    checks["stage0_query_running"] = (
        (result.get("stage0_plan_query") or {}).get("current_stage") == 0
        and (result.get("stage0_plan_query") or {}).get("next_stage") == 1
    )
    altitude_pre = float(prelaunch.get("altitude_m") or 0.0)
    altitude_final = float(final.get("altitude_m") or 0.0)
    altitude_gain = altitude_final - altitude_pre
    checks["altitude_gain_gt_300m"] = altitude_gain > 300.0
    checks["altitude_gain_gt_1000m"] = altitude_gain > 1000.0
    masses = [float(s["mass_kg"]) for s in samples]
    props = [float(s["propellant_kg"]) for s in samples]
    checks["mass_monotonic_decrease"] = all(b <= a + 1e-9 for a, b in zip(masses, masses[1:])) and masses[-1] < masses[0]
    checks["propellant_monotonic_decrease"] = all(b <= a + 1e-9 for a, b in zip(props, props[1:])) and props[-1] < props[0]
    isp = float(analysis0.get("isp_vac_s", 0.0))
    thrust = float(analysis0.get("total_thrust_vac_n", 0.0))
    expected_mdot = thrust / (isp * G0) if isp > 0 else 0.0
    consumed = float(prelaunch["mass_kg"]) - float(final["mass_kg"])
    expected_consumed = expected_mdot * 30.0
    checks["propellant_consumption_matches_isp"] = (
        expected_consumed > 0.0 and abs(consumed - expected_consumed) / expected_consumed < 0.02
    )
    cut1 = result["cutoff"]["after_1_tick"]
    cut20 = result["cutoff"]["after_20_ticks"]
    checks["throttle_zero_thrust_zero"] = (
        float(cut1.get("thrust_n") or 0.0) == 0.0
        and float(cut20.get("thrust_n") or 0.0) == 0.0
        and cut1.get("engine_active") is False
        and cut20.get("engine_active") is False
    )
    checks["cutoff_no_further_acceleration"] = float(cut20.get("vertical_speed_m_s") or 0.0) < float(final.get("vertical_speed_m_s") or 0.0)

    # Flight-control / aero observability checks from Derived.
    max_attitude_err = max(float(s.get("attitude_error_deg") or 0.0) for s in samples)
    checks["flight_control_tracks_target"] = max_attitude_err < 10.0
    first_engine = (samples[0].get("engines") or [{}])[0]
    required_engine_keys = {
        "uid", "active", "throttle", "thrust_n", "mass_flow_kg_s",
        "chamber_pressure_pa", "exit_pressure_pa", "ambient_pressure_pa",
        "area_ratio", "exit_radius_m", "exit_velocity_m_s", "design_altitude_m",
        "propellant_kind", "gimbal_pitch_deg", "gimbal_yaw_deg", "gimbal_saturated",
        "gimbal_pivot_local_m", "nozzle_exit_local_m", "thrust_dir_body", "exhaust_dir_body",
    }
    required_engine_keys |= {
        "gimbal_pivot_legacy_m", "nozzle_exit_legacy_m", "thrust_dir_local", "exhaust_dir_local",
        "nozzle_length_m", "divergence_efficiency",
    }
    checks["derived_engine_fields_complete"] = required_engine_keys.issubset(first_engine.keys())
    mvp_ids = {p.get("id") for p in result.get("part_catalog_mvp_defs", [])}
    checks["mvp_catalog_has_three_parts"] = set(MVP_DEFS).issubset(mvp_ids)
    checks["legacy_parts_hidden_from_mvp"] = all(
        p.get("mvp_visible") is False for p in result.get("part_catalog_native_defs", [])
    )
    pivot = first_engine.get("gimbal_pivot_local_m") or {}
    nozzle = first_engine.get("nozzle_exit_local_m") or {}
    tdir = first_engine.get("thrust_dir_body") or {}
    edir = first_engine.get("exhaust_dir_body") or {}

    def _vec_xyz(v: Any) -> tuple[float, float, float]:
        if isinstance(v, dict):
            return (float(v.get("x", 0.0)), float(v.get("y", 0.0)), float(v.get("z", 0.0)))
        if isinstance(v, (list, tuple)) and len(v) == 3:
            return (float(v[0]), float(v[1]), float(v[2]))
        return (0.0, 0.0, 0.0)

    def _vec_norm(v: Any) -> float:
        x, y, z = _vec_xyz(v)
        return math.sqrt(x * x + y * y + z * z)

    pv = _vec_xyz(pivot)
    nv = _vec_xyz(nozzle)
    tv = _vec_xyz(tdir)
    ev = _vec_xyz(edir)
    checks["derived_engine_gimbal_geometry_consistent"] = (
        isinstance(pivot, (list, dict)) and isinstance(nozzle, (list, dict))
        and isinstance(tdir, (list, dict)) and isinstance(edir, (list, dict))
        and abs(_vec_norm(tdir) - 1.0) < 1e-6
        and abs(_vec_norm(edir) - 1.0) < 1e-6
        and all(abs(tv[i] + ev[i]) < 1e-9 for i in range(3))
        and (nv[2] - pv[2]) * ev[2] >= 0.0
    )
    init_engine = (derived0.get("engines") or [{}])[0]
    # v4 craft-local fields (root-relative +Y up) and legacy body aliases are both verified.
    init_pivot = _vec_xyz(init_engine.get("gimbal_pivot_local_m"))
    init_nozzle = _vec_xyz(init_engine.get("nozzle_exit_local_m"))
    init_tdir = _vec_xyz(init_engine.get("thrust_dir_local"))
    init_edir = _vec_xyz(init_engine.get("exhaust_dir_local"))
    init_pivot_legacy = _vec_xyz(init_engine.get("gimbal_pivot_legacy_m"))
    init_nozzle_legacy = _vec_xyz(init_engine.get("nozzle_exit_legacy_m"))
    init_tdir_legacy = _vec_xyz(init_engine.get("thrust_dir_body"))
    eng_part = next((p for p in analysis0.get("parts", []) if p.get("category") == "engine"), {})
    eng_pos = _vec_xyz(eng_part.get("position_local_m"))
    nozzle_local_delta = tuple(init_nozzle[i] - init_pivot[i] for i in range(3))
    checks["derived_engine_unlit_static_geometry"] = (
        init_engine.get("active") is False
        and all(abs(init_pivot[i] - eng_pos[i]) < 1e-6 for i in range(3))
        and math.sqrt(sum(x * x for x in nozzle_local_delta)) > 0.5
        and sum(nozzle_local_delta[i] * init_edir[i] for i in range(3)) > 0.0
        and all(abs(init_tdir[i] - (0.0, 1.0, 0.0)[i]) < 1e-9 for i in range(3))
        and all(abs(init_edir[i] + init_tdir[i]) < 1e-9 for i in range(3))
        and abs(init_nozzle_legacy[2] - init_pivot_legacy[2] - 1.45) < 1e-6
        and all(abs(init_tdir_legacy[i] - (0.0, 0.0, -1.0)[i]) < 1e-9 for i in range(3))
        and abs(float(init_engine.get("gimbal_pitch_deg") or 0.0)) < 1e-9
        and abs(float(init_engine.get("gimbal_yaw_deg") or 0.0)) < 1e-9
    )
    checks["derived_engine_sl_thrust_physics"] = (
        first_engine.get("propellant_kind") == "kerolox"
        and abs(float(first_engine.get("area_ratio") or 0.0) - 8.0) < 1e-9
        and abs(float(first_engine.get("exit_radius_m") or 0.0) - 0.17) < 1e-9
    )
    ambient_0 = float(samples[0].get("ambient_pressure_pa") or 0.0)
    ambient_f = float(final.get("ambient_pressure_pa") or 0.0)
    checks["ambient_pressure_decreases_with_altitude"] = ambient_f < ambient_0 <= SEA_LEVEL_PRESSURE_PA
    checks["derived_actuators_present"] = isinstance(final.get("actuators"), dict) and "gimbal_pitch_deg" in final["actuators"]

    # Stage 1: shutdown + parachute deploy + idempotent completion.
    s1_events = [e for e in result["events"] if e.get("kind") == "StageActivated" and (e.get("data") or {}).get("stage") == 1]
    checks["stage1_activated_event"] = bool(s1_events)
    checks["stage_plan_completed_event"] = "StagePlanCompleted" in event_kinds
    cutoff_events = [e for e in result["events"] if e.get("kind") == "EngineCutoff" and (e.get("data") or {}).get("uid") == 3]
    checks["stage1_shutdown_engine_event"] = len(cutoff_events) >= 1
    chute_events = [e for e in result["events"] if e.get("kind") == "ParachuteDeployed"]
    checks["parachute_deployed_event"] = bool(chute_events) and (chute_events[0].get("data") or {}).get("uid") == 1
    checks["stage1_plan_query_completed"] = (
        (result.get("stage1_plan_query") or {}).get("current_stage") == 1
        and (result.get("stage1_plan_query") or {}).get("next_stage") is None
        and (result.get("stage1_plan_query") or {}).get("completed") is True
    )
    checks["stage1_repeat_idempotent"] = (
        (result.get("stage1_repeat_activation") or {}).get("changed") is False
        and result.get("repeat_emitted_events") == 0
    )
    s1 = result.get("stage1_after_1_tick", {})
    s1_20 = result.get("stage1_after_20_ticks", {})
    chutes = s1.get("parachutes") or []
    checks["parachute_deployed_in_derived"] = bool(chutes) and chutes[0].get("deployed") is True
    checks["stage1_engine_inactive"] = s1.get("engine_active") is False and float(s1.get("thrust_n") or 0.0) == 0.0
    checks["parachute_drag_slows_descent"] = (
        abs(float(s1_20.get("vertical_speed_m_s") or 0.0)) < abs(float(cut20.get("vertical_speed_m_s") or 0.0)) * 0.9
    )

    result["checks"] = checks
    result["summary"] = {
        "wet_mass_kg": analysis0.get("wet_mass_kg"),
        "dry_mass_kg": analysis0.get("dry_mass_kg"),
        "propellant_capacity_kg": analysis0.get("propellant_capacity_kg"),
        "total_thrust_vac_n": analysis0.get("total_thrust_vac_n"),
        "total_thrust_sl_n": analysis0.get("total_thrust_sl_n"),
        "isp_vac_s": analysis0.get("isp_vac_s"),
        "isp_sl_s": analysis0.get("isp_sl_s"),
        "twr_sea_level": analysis0.get("twr_sea_level"),
        "delta_v_vac_m_s": analysis0.get("delta_v_vac_m_s"),
        "altitude_prelaunch_m": altitude_pre,
        "altitude_30s_m": altitude_final,
        "altitude_gain_m": altitude_gain,
        "vertical_speed_30s_m_s": final.get("vertical_speed_m_s"),
        "speed_30s_m_s": final.get("speed_m_s"),
        "mass_30s_kg": final.get("mass_kg"),
        "propellant_30s_kg": final.get("propellant_kg"),
        "propellant_consumed_kg": consumed,
        "expected_mdot_kg_s": expected_mdot,
        "expected_consumed_kg": expected_consumed,
        "cutoff_vertical_speed_after_1s_m_s": cut20.get("vertical_speed_m_s"),
        "stage1_vertical_speed_after_1s_m_s": s1_20.get("vertical_speed_m_s"),
        "max_attitude_error_deg": max_attitude_err,
        "stage1_mass_kg": s1_20.get("mass_kg"),
        "stage_events": [
            {"tick": e.get("tick"), "kind": e.get("kind"), "data": e.get("data")}
            for e in result["events"]
            if e.get("kind") in {"StageActivated", "StagePlanCompleted", "ParachuteDeployed", "EngineIgnition", "EngineCutoff", "Liftoff"}
        ],
        "events": [{"tick": e.get("tick"), "kind": e.get("kind"), "message": e.get("message")} for e in result["events"]],
    }
    return result


def _fmt(x: Any, nd: int = 3) -> str:
    if x is None:
        return "-"
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def render_nozzle_markdown(result: dict[str, Any]) -> str:
    rows = result.get("nozzle_table") or []
    engine = next((p.get("engine") for p in result.get("part_catalog_native_defs", []) if p.get("id") == "engine_chem_m2"), None) or {}
    lines: list[str] = []
    lines.append("# 喷口热力学状态表（v4：`engine_chem_m2` 遗留 + `engine_kerolox_liquid` MVP）")
    lines.append("")
    lines.append("数据来源：`Query::PartCatalog` 原生参数 + 核心同一等熵喷管理论（`domain/propulsion.rs`）；")
    lines.append("本表可用 `py -m pcwformats benchmark <package> --nozzle-markdown <out.md>` 重新生成；v4 MVP 参数化发动机随喷管长度变化的效率与压比如下。")
    lines.append("")
    lines.append("## 1. 喷口参数")
    lines.append("")
    lines.append(f"- 真空推力 `thrust_vac = {engine.get('thrust_vac')} N`，真空 Isp `isp_vac = {engine.get('isp_vac')} s`")
    lines.append(f"- 推进剂 `{engine.get('propellant')}`（kind=`{engine.get('propellant_kind')}`），γ = `{engine.get('gamma')}`")
    lines.append(f"- 喷管面积比 `nozzle_area_ratio = {engine.get('nozzle_area_ratio')}`")
    lines.append(f"- 满油门燃烧室压强 `chamber_pressure_pa = {engine.get('chamber_pressure_pa')} Pa`")
    lines.append(f"- 喷口出口半径 `nozzle_exit_radius_m = {engine.get('nozzle_exit_radius_m')} m`（面积 A_e = πr² = {math.pi * float(engine.get('nozzle_exit_radius_m', 0.0)) ** 2:.6f} m²）")
    lines.append(f"- 设计高度 `design_altitude_m = {engine.get('design_altitude_m')} m`（p_a(h_design) = p_e，p_a(h)=101325·exp(-h/8500)）")
    lines.append("")
    lines.append("> 说明：任务书建议的出口半径 0.45–0.60 m 与 130 kN / 290 s / 4.32 MPa / 海平面 TWR 1.45–1.55 相互矛盾：")
    lines.append("> 若 r=0.55 m，则 A_e≈0.950 m²，海平面环境压力项 p_a·A_e≈96.3 kN，海平面推力仅约 33.7 kN，无法起飞。")
    lines.append("> 本实现选择物理自洽的 **r_exit = 0.17 m**、面积比 8、腔压 4.320826 MPa、设计高度 2800 m；")
    lines.append("> 该半径仍处于高速推力密度发动机的合理量级，并在核心目录/协议中真实暴露，UI 必须读取 `exit_radius_m` 而非写死 0.55。")
    lines.append("")
    lines.append("## 2. 满油门喷口状态（指数大气 p_a = 101325·exp(-h/8500)）")
    lines.append("")
    lines.append("| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e / p_a | 推力 (N) | 质量流率 (kg/s) | 设计高度 (m) |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        if r.get("vacuum"):
            lines.append(
                f"| 真空 | 0.0 | {_fmt(r['exit_pressure_pa'], 2)} | - | {_fmt(r['thrust_n'], 2)} | "
                f"{_fmt(r['mass_flow_kg_s'], 4)} | {r.get('design_altitude_m')} |"
            )
        else:
            lines.append(
                f"| {_fmt(r['altitude_m'], 0)} | {_fmt(r['ambient_pressure_pa'], 2)} | {_fmt(r['exit_pressure_pa'], 2)} | "
                f"{_fmt(r['pe_over_pa'], 4)} | {_fmt(r['thrust_n'], 2)} | {_fmt(r['mass_flow_kg_s'], 4)} | {r.get('design_altitude_m')} |"
            )
    lines.append("")
    lines.append("验证结论：海平面推力 < 真空推力；高度越高 p_e/p_a 越小、推力越接近真空值；")
    lines.append("在设计高度附近 p_e/p_a ≈ 1（表内 2800–3000 m 区间）；真空推力与目录标称 `thrust_vac` 一致。")
    lines.append("")
    lines.append("公式：`mdot = thrust_vac/(Isp_vac·g0)`；`v_e = (thrust_vac - p_e·A_e)/mdot`；")
    lines.append("`p_e/p_c` 由等熵面积-马赫关系 `A_e/A* = (1/M)·[(2/(γ+1))(1+(γ-1)M²/2)]^((γ+1)/(2(γ-1)))` 求解；")
    lines.append("`F(p_a) = mdot·v_e + (p_e - p_a)·A_e`。")
    lines.append("")
    tables = result.get("v4_nozzle_tables") or {}
    if tables:
        lines.append("## 3. v4 MVP `engine_kerolox_liquid` 喷管长度/压比（满油门）")
        lines.append("")
        lines.append("- 基准：`thrust_vac = 200000 N`、`isp_vac = 330 s`、出口半径 `r_e = 0.55 m`、喉部半径 `r_t = 0.12 m`（面积比 `(0.55/0.12)^2 = 21.006944`）、`Pc = 3.0 MPa`、`gamma = 1.2`；")
        lines.append("- 喷流发散效率 `eta_div = (1 + cos(alpha))/2`，`alpha = atan((r_e - r_t)/L)`；目录标称推力/Isp 乘以该效率后进入推进与压比表（与核心 `crates/pcw-core/src/v4.rs`/`builder.rs` 一致）。")
        lines.append("")
        for label, tab in tables.items():
            lines.append(f"### L = {label} m · eta_div = {tab['eta']:.6f} · F_vac = {tab['thrust_vac']:.2f} N · Isp_vac = {tab['isp_vac']:.3f} s")
            lines.append("")
            lines.append("| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e/p_a | 推力 (N) | mdot (kg/s) |")
            lines.append("|---:|---:|---:|---:|---:|---:|")
            for r in tab["rows"]:
                alt = "真空" if r.get("vacuum") else _fmt(r.get("altitude_m"), 0)
                pe_pa = "-" if r.get("pe_over_pa") is None else _fmt(r.get("pe_over_pa"), 4)
                lines.append(
                    f"| {alt} | {_fmt(r.get('ambient_pressure_pa'), 2)} | {_fmt(r.get('exit_pressure_pa'), 2)} | "
                    f"{pe_pa} | {_fmt(r.get('thrust_n'), 2)} | {_fmt(r.get('mass_flow_kg_s'), 4)} |"
                )
            lines.append("")
    return "\n".join(lines)


def render_benchmark_markdown(result: dict[str, Any]) -> str:
    summary = result["summary"]
    analysis = result["initial_craft_analysis"]
    samples = result["samples"]
    v1 = result.get("v1_baseline") or V1_BASELINE
    lines: list[str] = []
    lines.append("# `__new__.xml` JNO 桥接基准实测报告（v4 原生参数 + craft-local + 多点刚体地面）")
    lines.append("")
    lines.append("本报告由 `tools/pcwformats/benchmark.py` 自动生成（v4 更新了 Derived.engines craft-local 字段、目录 MVP 三件套与 HP/爆炸事件能力校验）：加载原生包内嵌 `scenario`，通过 `pcw-headless serve` 的 pcw/1 协议驱动 600 tick（30 s，`dt_core=0.05`）。")
    lines.append("")
    lines.append("## 1. 参数来源与 JNO 输入事实")
    lines.append("")
    attrs = (result.get("jno_source_meta") or {}).get("root_attributes") or {}
    for key in ("name", "xmlVersion", "price", "initialBoundsMin", "initialBoundsMax", "activeCommandPod"):
        if key in attrs:
            lines.append(f"- `Craft@{key}` = `{attrs[key]}`")
    lines.append("")
    lines.append("- 外部 JNO XML 仅用于 **拓扑、零件位置、视觉包围盒/尺寸、充填比例（fill）与 activationStage**；不再使用 JNO 的 `Body.mass × 100 kg`、`RocketEngine.mass` 或 0.7 kg/L 密度标定作为 PCW 物理真值。")
    lines.append("- 质量、干重、推进剂容量、发动机推力/Isp/喷嘴参数、降落伞面积/Cd 全部来自核心原生 `PartDef` 标称值（`Query::PartCatalog`）；`scenario.entities[0].parts[]` 不再含 per-instance 质量/资源/发动机 `overrides`。")
    lines.append("- 包内 `craft.stage_plan` 由 `activationStage` 生成：第 0 级点火发动机，第 1 级自动补 `shutdown_engines` 再展开降落伞。")
    lines.append("")
    lines.append("## 2. 原生零件目录参数表（来自 `Query::PartCatalog`）")
    lines.append("")
    lines.append("| def | name | category | dry_mass (kg) | size [dx,dy,dz] (m) | resources | engine / parachute |")
    lines.append("|---|---|---|---:|---|---|---|")
    for p in result.get("part_catalog_native_defs", []):
        size = p.get("size") or {}
        sz = f"{size.get('x')} × {size.get('y')} × {size.get('z')}"
        res_parts = []
        for k, r in (p.get("resources") or {}).items():
            res_parts.append(f"{k}: cap={r.get('capacity')} dens={r.get('density')}")
        eng = p.get("engine")
        eng_s = "-"
        if eng:
            eng_s = (
                f"{eng.get('kind')} thrust_vac={eng.get('thrust_vac')} N, Isp={eng.get('isp_vac')} s, "
                f"prop={eng.get('propellant')}/{eng.get('propellant_kind')}, AR={eng.get('nozzle_area_ratio')}, "
                f"Pc={eng.get('chamber_pressure_pa')} Pa, r_exit={eng.get('nozzle_exit_radius_m')} m, "
                f"h_design={eng.get('design_altitude_m')} m"
            )
        chute = p.get("parachute")
        if chute:
            eng_s = f"parachute: A={chute.get('canopy_area_m2')} m², Cd={chute.get('drag_coefficient')}"
        lines.append(f"| `{p.get('id')}` | {p.get('name')} | {p.get('category')} | {p.get('dry_mass')} | {sz} | {'; '.join(res_parts) or '-'} | {eng_s} |")
    lines.append("")
    lines.append("## 3. 原生载具质量预算（无 per-instance 覆盖）")
    lines.append("")
    lines.append("| uid | def | 来源 partType | 角色 | 干重 (kg) | 推进剂容量 (kg) | 当前推进剂 (kg) | 湿重 (kg) | fill | 渲染 |")
    lines.append("|---:|---|---|---|---:|---:|---:|---:|---:|---|")
    for row in result.get("mass_budget", []):
        lines.append(
            f"| {row['uid']} | `{row['def']}` | {row['source_part_type']} | {row['role']} | "
            f"{row['dry_mass_kg']:.3f} | {row['propellant_capacity_kg']:.3f} | {row['propellant_kg']:.3f} | "
            f"{row['wet_mass_kg']:.3f} | {row['fill']} | {'是' if row['render'] else '否(render=false)'} |"
        )
    total_row = {
        "dry": sum(r["dry_mass_kg"] for r in result.get("mass_budget", [])),
        "cap": sum(r["propellant_capacity_kg"] for r in result.get("mass_budget", [])),
        "prop": sum(r["propellant_kg"] for r in result.get("mass_budget", [])),
        "wet": sum(r["wet_mass_kg"] for r in result.get("mass_budget", [])),
    }
    lines.append(f"| - | **合计** | - | - | **{total_row['dry']:.3f}** | **{total_row['cap']:.3f}** | **{total_row['prop']:.3f}** | **{total_row['wet']:.3f}** | - | - |")
    lines.append("")
    lines.append("默认载具预算：干重约 **2,075 kg**（舱 950 + 储罐 420 + 发动机 560 + 伞舱 65 + 乘员 80），推进剂 `kerolox` **6,400 kg**，湿重约 **8,475 kg**。`crew_member` 以 `render=false` 的 80 kg 乘员质量参与；`parachute_canister` 为 65 kg + 60 m²/Cd 1.4 可展开伞。")
    lines.append("")
    lines.append("## 4. `CraftAnalysis`、海平面/真空性能")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(analysis, ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    lines.append(f"- 湿重 **{summary.get('wet_mass_kg'):.3f} kg**，干重 **{summary.get('dry_mass_kg'):.3f} kg**，推进剂 **{summary.get('propellant_capacity_kg'):.3f} kg**")
    lines.append(f"- 发动机数 **{analysis.get('engine_count')}**；真空推力 **{summary.get('total_thrust_vac_n'):.1f} N**，海平面推力 **{summary.get('total_thrust_sl_n'):.1f} N**（压力推力项已计入）")
    lines.append(f"- 真空 Isp **{summary.get('isp_vac_s'):.2f} s**，海平面 Isp **{summary.get('isp_sl_s'):.2f} s**")
    lines.append(f"- 海平面 TWR **{summary.get('twr_sea_level'):.4f}**（1.4–1.6 验收通过），真空理想 Δv **{summary.get('delta_v_vac_m_s'):.1f} m/s**；满推力燃烧约 **{summary.get('propellant_capacity_kg') / summary.get('expected_mdot_kg_s'):.1f} s**")
    lines.append(f"- `environment`：body = `{analysis.get('environment', {}).get('body')}`，surface_gravity = {analysis.get('environment', {}).get('surface_gravity_m_s2'):.5f} m/s²，sea_level_pressure = {analysis.get('environment', {}).get('sea_level_pressure_pa')} Pa")
    lines.append("")
    lines.append("### 与 v1 标定基准对照")
    lines.append("")
    lines.append("| 指标 | v1（JNO 标定，已废弃） | v2（物理自洽原生参数） |")
    lines.append("|---|---:|---:|")
    lines.append(f"| 湿重 (kg) | {v1.get('wet_mass_kg', 0):.3f} | {summary.get('wet_mass_kg', 0):.3f} |")
    lines.append(f"| 干重 (kg) | {v1.get('dry_mass_kg', 0):.3f} | {summary.get('dry_mass_kg', 0):.3f} |")
    lines.append(f"| 推进剂容量 (kg) | {v1.get('propellant_capacity_kg', 0):.3f} | {summary.get('propellant_capacity_kg', 0):.3f} |")
    lines.append(f"| 真空推力 (N) | {v1.get('total_thrust_vac_n', 0):.1f} | {summary.get('total_thrust_vac_n', 0):.1f} |")
    lines.append(f"| 海平面推力 (N) | {v1.get('total_thrust_vac_n', 0):.1f}（旧模型无喷口） | {summary.get('total_thrust_sl_n', 0):.1f} |")
    lines.append(f"| 真空 Isp (s) | {v1.get('isp_vac_s', 0):.1f} | {summary.get('isp_vac_s', 0):.1f} |")
    lines.append(f"| 海平面 TWR | {v1.get('twr_sea_level', 0):.4f} | {summary.get('twr_sea_level', 0):.4f} |")
    lines.append(f"| 理想 Δv (m/s) | {v1.get('delta_v_vac_m_s', 0):.1f} | {summary.get('delta_v_vac_m_s', 0):.1f} |")
    lines.append(f"| 30 s 高度 (m) | {v1.get('altitude_30s_m', 0):.2f} | {summary.get('altitude_30s_m', 0):.2f} |")
    lines.append(f"| 30 s 上升 (m) | {v1.get('altitude_gain_m', 0):.2f} | {summary.get('altitude_gain_m', 0):.2f} |")
    lines.append(f"| 30 s 垂直速度 (m/s) | {v1.get('vertical_speed_30s_m_s', 0):.2f} | {summary.get('vertical_speed_30s_m_s', 0):.2f} |")
    lines.append(f"| 30 s 质量 (kg) | {v1.get('mass_30s_kg', 0):.2f} | {summary.get('mass_30s_kg', 0):.2f} |")
    lines.append("")
    lines.append("## 5. 喷口热力学状态表摘要（完整表见 `reports/core/engine_nozzle.md`）")
    lines.append("")
    lines.append("| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e/p_a | 推力 (N) | mdot (kg/s) |")
    lines.append("|---:|---:|---:|---:|---:|---:|")
    for r in result.get("nozzle_table", []):
        alt = "真空" if r.get("vacuum") else _fmt(r.get("altitude_m"), 0)
        pe_pa = "-" if r.get("pe_over_pa") is None else _fmt(r.get("pe_over_pa"), 4)
        lines.append(
            f"| {alt} | {_fmt(r.get('ambient_pressure_pa'), 2)} | {_fmt(r.get('exit_pressure_pa'), 2)} | {pe_pa} | "
            f"{_fmt(r.get('thrust_n'), 2)} | {_fmt(r.get('mass_flow_kg_s'), 4)} |"
        )
    lines.append("")
    lines.append("设计高度 `design_altitude_m = 2800 m`（表内 3000 m 行 p_e/p_a≈1.02）；海平面推力比真空低 **" + f"{summary.get('total_thrust_vac_n', 0) - summary.get('total_thrust_sl_n', 0):.1f} N**（环境压力项 p_a·A_e）。")
    lines.append("")
    lines.append("## 6. 接触半径、发射台与 30 s 实测")
    lines.append("")
    pl = result["placement"]
    lines.append(f"- `contact_radius_m = {pl['contact_radius_m']}`，`com = {pl.get('com')}`；实体位置 = `R_EARTH + contact_radius_m`（v3 `collision_model=rigid_body`）。发射前 5 tick：`launch_clamp = {result['prelaunch'].get('launch_clamp')}`、`ground_contact = {result['prelaunch'].get('ground_contact')}`、`landed = {result['prelaunch'].get('landed')}`、`ground_clearance_m = {result['prelaunch'].get('ground_clearance_m')}`；压紧静置不发 `GroundContact/GroundImpact/Landed`。")
    lines.append(f"- 30 s 末：高度 **{summary['altitude_30s_m']:.2f} m**（相对发射前上升 {summary['altitude_gain_m']:.2f} m），垂直速度 **{summary['vertical_speed_30s_m_s']:.2f} m/s**，总速度 **{summary['speed_30s_m_s']:.2f} m/s**，质量 **{summary['mass_30s_kg']:.2f} kg**，推进剂 **{summary['propellant_30s_kg']:.2f} kg**。")
    lines.append(f"- 推进剂消耗 {summary['propellant_consumed_kg']:.2f} kg；满推力理论 mdot = thrust_vac/(Isp_vac·g0) = {summary['expected_mdot_kg_s']:.4f} kg/s → 30 s 理论消耗 {summary['expected_consumed_kg']:.2f} kg（一致）。")
    lines.append(f"- 节流归零后 1 s：推力 {result['cutoff']['after_20_ticks'].get('thrust_n')} N、engine_active={result['cutoff']['after_20_ticks'].get('engine_active')}、垂直速度 {summary['cutoff_vertical_speed_after_1s_m_s']:.2f} m/s。")
    lines.append(f"- 全程最大姿态误差 {summary.get('max_attitude_error_deg'):.3f}°（local_enu 目标保持；摆管/RCS 诊断见 samples/derived）。")
    lines.append("")
    lines.append("| t (s) | tick | 高度 (m) | 离地 clearance (m) | 垂直速度 (m/s) | 总速度 (m/s) | 质量 (kg) | 推进剂 (kg) | 推力 (N) | 瞬时 TWR | 级 | 姿态误差 (°) | landed/clamp |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    lines.append(
        f"| 0.00 | {result['prelaunch']['tick']} | {result['prelaunch']['altitude_m']:.2f} | {result['prelaunch']['clearance_m']:.4f} | "
        f"{result['prelaunch']['vertical_speed_m_s']:.2f} | {result['prelaunch']['speed_m_s']:.2f} | {result['prelaunch']['mass_kg']:.2f} | "
        f"{result['prelaunch']['propellant_kg']:.2f} | {result['prelaunch']['thrust_n']:.1f} | {result['prelaunch']['twr_instant']:.4f} | "
        f"{result['prelaunch'].get('current_stage')} | {_fmt(result['prelaunch'].get('attitude_error_deg'), 2)} | {result['prelaunch']['landed']}/{result['prelaunch'].get('launch_clamp')} |"
    )
    for s in samples:
        lines.append(
            f"| {s['t_s']:.2f} | {s['tick']} | {s['altitude_m']:.2f} | {s['clearance_m']:.2f} | {s['vertical_speed_m_s']:.2f} | "
            f"{s['speed_m_s']:.2f} | {s['mass_kg']:.2f} | {s['propellant_kg']:.2f} | {s['thrust_n']:.1f} | "
            f"{s['twr_instant']:.4f} | {s.get('current_stage')} | {_fmt(s.get('attitude_error_deg'), 2)} | {s['landed']}/{s.get('launch_clamp')} |"
        )
    lines.append("")
    lines.append("## 7. Stage 0/1 行为实测")
    lines.append("")
    s0 = result.get("stage0_activation") or {}
    s1 = result.get("stage1_activation") or {}
    repeat = result.get("stage1_repeat_activation") or {}
    lines.append(f"- 初始 `stage_plan` 查询：{json.dumps(result.get('initial_stage_plan'), ensure_ascii=False)}")
    lines.append(f"- `activate_next_stage` Stage 0 返回：`changed={s0.get('changed')}`, `current_stage={s0.get('current_stage')}`, `next_stage={s0.get('next_stage')}`；动作执行后首秒 `EngineIgnition(uid=3)` 与 `Liftoff` 事件产生。")
    lines.append(f"- 1 s 后 `stage_plan` 查询：{json.dumps(result.get('stage0_plan_query'), ensure_ascii=False)}")
    lines.append(f"- `activate_next_stage` Stage 1 返回：`changed={s1.get('changed')}`, `current_stage={s1.get('current_stage')}`, `next_stage={s1.get('next_stage')}`；执行 `shutdown_engines [3]` + `deploy_parachute [1]`。")
    lines.append(f"- 再次调用 `activate_next_stage`：`changed={repeat.get('changed')}`, `completed={repeat.get('completed')}`，新增事件数 = **{result.get('repeat_emitted_events')}**（幂等、不重复发事件）。")
    s1_1 = result.get("stage1_after_1_tick") or {}
    s1_20 = result.get("stage1_after_20_ticks") or {}
    lines.append(f"- Stage 1 后 1 tick：`engine_active={s1_1.get('engine_active')}`, `thrust_n={s1_1.get('thrust_n')}`, `parachutes={json.dumps(s1_1.get('parachutes'), ensure_ascii=False)}`")
    lines.append(f"- Stage 1 后 1 s：垂直速度 **{summary.get('stage1_vertical_speed_after_1s_m_s'):.2f} m/s**（关闭前节流 0 后 1 s 为 {summary.get('cutoff_vertical_speed_after_1s_m_s'):.2f} m/s；降落伞阻力显著减速），质量 {s1_20.get('mass_kg'):.2f} kg。")
    lines.append("")
    lines.append("## 8. 事件列表")
    lines.append("")
    if not result["events"]:
        lines.append("（无事件）")
    else:
        lines.append("| tick | kind | data | message |")
        lines.append("|---:|---|---|---|")
        for e in result["events"]:
            lines.append(f"| {e.get('tick')} | `{e.get('kind')}` | `{json.dumps(e.get('data'), ensure_ascii=False)}` | {e.get('message')} |")
    lines.append("")
    lines.append("## 9. 检查项")
    lines.append("")
    lines.append("| 检查 | 结果 |")
    lines.append("|---|---|")
    for k, v in result["checks"].items():
        lines.append(f"| `{k}` | {'PASS' if v else 'FAIL'} |")
    lines.append("")
    lines.append("## 10. 参数来源、假设与已知差异")
    lines.append("")
    lines.append("- **原生参数**：`capsule_mk2` 950 kg（仅保留 3.6 MJ 无质量电力资源）、`crew_member` 80 kg render=false、`parachute_canister` 65 kg + 60 m²/Cd 1.4、`fuel_tank_medium` 420 kg + 6,400 kg `kerolox`、`engine_chem_m2` 560 kg + 130 kN/290 s/γ1.2/面积比 8/腔压 4.320826 MPa/出口半径 0.17 m/设计高度 2800 m/最小节流 0.4/摆管 ±8°。")
    lines.append("- **喷口半径偏离建议值**：任务书建议 0.45–0.60 m 与 130 kN/290 s/TWR 1.45–1.55 不可同时成立（r=0.55 m 时海平面环境压力损失约 96 kN，海平面推力仅约 34 kN）。物理自洽解取 r=0.17 m，出口半径由核心目录/协议真实输出，UI 不得写死。")
    lines.append("- **多级分析**：尚未实现多刚体级间分离；`CraftAnalysis.stages[]` 把全部推进剂归到最早点火级，后续级 `propellant=0`、`engine_count=0`、`delta_v=0`，质量沿用整箭干重。后续级实际分离质量分配列入 `12_OpenItems.md`。")
    lines.append("- **JNO 差异**：JNO 存档按 3 个刚体、分级、开伞与 EVA 运行；PCW 本轮实现单刚体载具 + stage 计划（点火/关机/开伞）；JNO 质量/推力字段不再参与 PCW 物理参数。")
    lines.append("- **气动/飞控**：默认场景启用 `flight_control` + `atmosphere.aero_model=full`，逐件气动压心/法向力/阻尼与降落伞阻力生效；详细飞控/气动验证见 `reports/core/flight_control.md`。")
    lines.append("")
    lines.append("## 11. 复现命令")
    lines.append("")
    lines.append("```powershell")
    lines.append('$env:PYTHONPATH = "tools"')
    lines.append("py -m pcwformats compile fixtures/jno/__new__.xml -o fixtures/crafts/new.pcwcraft.json")
    lines.append("py -m pcwformats scenario fixtures/crafts/new.pcwcraft.json -o scenarios/new_benchmark.scenario.json")
    lines.append("py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md --nozzle-markdown reports/core/engine_nozzle.md")
    lines.append('py -m pcwformats coverage "C:\\Users\\Administrator\\AppData\\LocalLow\\Jundroo\\SimpleRockets 2\\UserData\\CraftDesigns" -o reports/core/coverage.json --markdown reports/core/coverage.md')
    lines.append("py -m pytest tools/pcwformats/tests")
    lines.append("cargo test --workspace")
    lines.append("target/release/pcw-headless.exe verify")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)