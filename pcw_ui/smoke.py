"""Headless automatic smoke for the ``first-flight`` acceptance scenario (no Qt required).

Uses a fresh ``pcw-headless serve`` session and the raw pcw/1 protocol exactly like the UI
does (source ``human:pcw_ui``): at tick 0 send throttle=1.0, step 600 ticks (30 s), gather
monotonic samples and events, then cut the throttle and verify thrust/acceleration stop.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .engine.client import EngineConnection

STANDARD_GRAVITY = 9.80665
ENTITY_ID = 1
SOURCE = "human:pcw_ui"
STEP_TICKS = 100
STEP_COUNT = 6  # 600 ticks total = 30 s at dt_core = 0.05


def _q_derived() -> dict:
    return {"op": "query", "query": {"query": "derived", "entity": ENTITY_ID}}


def _q_state() -> dict:
    return {"op": "query", "query": {"query": "state", "entity": ENTITY_ID}}


def run_auto_smoke(
    exe: str | Path,
    scenario: str | Path,
    source: str = SOURCE,
) -> Dict[str, Any]:
    result: Dict[str, Any] = {"scenario": str(scenario), "source": source}
    with EngineConnection(exe, scenario, source=source) as conn:
        hello = conn.hello(client="pcw_ui_auto_smoke")
        catalog = conn.part_catalog()
        result["hello"] = hello
        parts = catalog.get("parts", []) if isinstance(catalog, dict) else []
        result["catalog"] = {
            "protocol": catalog.get("protocol") if isinstance(catalog, dict) else None,
            "catalog": catalog.get("catalog") if isinstance(catalog, dict) else None,
            "count": catalog.get("count", len(parts)) if isinstance(catalog, dict) else 0,
            "ids": [p.get("id") for p in parts if isinstance(p, dict)],
        }
        engine_def = next((p for p in parts if isinstance(p, dict) and p.get("id") == "engine_chem_m"), None)
        isp_vac = float((engine_def or {}).get("engine", {}).get("isp_vac", 345.0))
        thrust_vac = float((engine_def or {}).get("engine", {}).get("thrust_vac", 60000.0))
        result["engine"] = {"def": "engine_chem_m", "isp_vac": isp_vac, "thrust_vac": thrust_vac}

        init_items = conn.batch([_q_state(), _q_derived()], source=source)
        if not all(it.get("ok") for it in init_items):
            raise RuntimeError(f"initial queries failed: {init_items}")
        state0 = init_items[0].get("result") or {}
        derived0 = init_items[1].get("result") or {}
        dt_core = float(derived0.get("coordinate_time_s", 0.0) or 0.0)
        # dt_core is not in Derived; take it from scenario JSON directly.
        try:
            raw_scenario = json.loads(Path(scenario).read_text(encoding="utf-8"))
            dt_core = float(raw_scenario.get("dt_core", 0.05) or 0.05)
        except Exception:
            dt_core = 0.05
        result["dt_core"] = dt_core

        def sample(tick: int, st: dict, d: dict) -> Dict[str, Any]:
            res = d.get("resources") or {}
            prop = res.get("propellant") if isinstance(res, dict) else None
            return {
                "tick": tick,
                "coord_time_s": d.get("coordinate_time_s"),
                "altitude_m": d.get("altitude_m"),
                "vertical_speed_m_s": d.get("vertical_speed_m_s"),
                "speed_m_s": d.get("speed_m_s"),
                "mass_kg": d.get("mass_kg"),
                "propellant_kg": (prop or {}).get("amount") if isinstance(prop, dict) else None,
                "landed": d.get("landed"),
                "engine_active": d.get("engine_active"),
                "thrust_n": d.get("thrust_n"),
                "mass_flow_kg_s": d.get("mass_flow_kg_s"),
                "thrust_to_weight": d.get("thrust_to_weight"),
                "throttle": (d.get("control") or st.get("control") or {}).get("throttle"),
                "position_frame_m": d.get("position_frame_m"),
                "attitude": (st.get("body") or {}).get("attitude"),
            }

        samples: List[Dict[str, Any]] = [sample(0, state0, derived0)]
        events: List[Dict[str, Any]] = []
        seen_event_keys = set()
        tick = 0
        throttle_sent = False
        # Send throttle=1.0 at tick 0 together with the first step batch, then keep stepping.
        for i in range(STEP_COUNT):
            ops: List[dict] = []
            if not throttle_sent:
                ops.append({"op": "command", "command": {"command": "send_input", "entity": ENTITY_ID, "throttle": 1.0}})
                throttle_sent = True
            ops.append({"op": "command", "command": {"command": "step", "ticks": STEP_TICKS}})
            ops.append(_q_state())
            ops.append(_q_derived())
            ops.append({"op": "query", "query": {"query": "events", "from_tick": 0}})
            items = conn.batch(ops, source=source)
            if not all(it.get("ok") for it in items):
                raise RuntimeError(f"step batch {i} failed: {items}")
            step_res = next(it.get("result") or {} for it, op in zip(items, ops) if op.get("op") == "command" and op["command"].get("command") == "step")
            st = next(it.get("result") or {} for it, op in zip(items, ops) if op.get("op") == "query" and op["query"].get("query") == "state")
            d = next(it.get("result") or {} for it, op in zip(items, ops) if op.get("op") == "query" and op["query"].get("query") == "derived")
            evs = next(it.get("result") or {} for it, op in zip(items, ops) if op.get("op") == "query" and op["query"].get("query") == "events")
            tick = int(step_res.get("tick", tick + STEP_TICKS))
            samples.append(sample(tick, st, d))
            # Events may be returned repeatedly when querying from_tick=0; dedupe by (tick, kind, id).
            raw_events = evs.get("events") if isinstance(evs, dict) else None
            if isinstance(raw_events, list):
                for ev in raw_events:
                    if not isinstance(ev, dict):
                        continue
                    key = (ev.get("id"), ev.get("tick"), ev.get("kind"))
                    if key not in seen_event_keys:
                        seen_event_keys.add(key)
                        events.append(ev)

        # Cut throttle to zero and verify engine stops and speed no longer increases.
        cutoff_ops = [
            {"op": "command", "command": {"command": "send_input", "entity": ENTITY_ID, "throttle": 0.0}},
            {"op": "command", "command": {"command": "step", "ticks": 1}},
            _q_state(),
            _q_derived(),
        ]
        items = conn.batch(cutoff_ops, source=source)
        if not all(it.get("ok") for it in items):
            raise RuntimeError(f"cutoff batch failed: {items}")
        cutoff_step = next(it.get("result") or {} for it, op in zip(items, cutoff_ops) if op.get("op") == "command" and op["command"].get("command") == "step")
        st_cut = next(it.get("result") or {} for it, op in zip(items, cutoff_ops) if op.get("op") == "query" and op["query"].get("query") == "state")
        d_cut = next(it.get("result") or {} for it, op in zip(items, cutoff_ops) if op.get("op") == "query" and op["query"].get("query") == "derived")
        cutoff_tick = int(cutoff_step.get("tick", tick + 1))
        cutoff_sample = sample(cutoff_tick, st_cut, d_cut)

        coast_ops = [
            {"op": "command", "command": {"command": "step", "ticks": 60}},
            _q_state(),
            _q_derived(),
        ]
        items = conn.batch(coast_ops, source=source)
        if not all(it.get("ok") for it in items):
            raise RuntimeError(f"coast batch failed: {items}")
        coast_step = items[0].get("result") or {}
        st_coast = items[1].get("result") or {}
        d_coast = items[2].get("result") or {}
        coast_tick = int(coast_step.get("tick", cutoff_tick + 60))
        coast_sample = sample(coast_tick, st_coast, d_coast)

        result.update(
            {
                "samples": samples,
                "events": events,
                "event_kinds": sorted({str(e.get("kind")) for e in events if e.get("kind")}),
                "cutoff": cutoff_sample,
                "coast": coast_sample,
            }
        )
        # Derived summary values for the report
        last = samples[-1]
        result["summary"] = {
            "tick": last["tick"],
            "coord_time_s": last["coord_time_s"],
            "altitude_m": last["altitude_m"],
            "vertical_speed_m_s": last["vertical_speed_m_s"],
            "speed_m_s": last["speed_m_s"],
            "mass_kg": last["mass_kg"],
            "propellant_kg": last["propellant_kg"],
            "thrust_n": last["thrust_n"],
            "mass_flow_kg_s": last["mass_flow_kg_s"],
            "thrust_to_weight": last["thrust_to_weight"],
            "landed": last["landed"],
            "burn_time_s": 30.0,
            "expected_propellant_used_kg": thrust_vac * 30.0 / (isp_vac * STANDARD_GRAVITY),
            "actual_propellant_used_kg": (samples[0]["propellant_kg"] - last["propellant_kg"])
            if isinstance(samples[0]["propellant_kg"], (int, float)) and isinstance(last["propellant_kg"], (int, float))
            else None,
            "cutoff_speed_m_s": cutoff_sample["speed_m_s"],
            "coast_speed_m_s": coast_sample["speed_m_s"],
            "cutoff_vertical_speed_m_s": cutoff_sample["vertical_speed_m_s"],
            "coast_vertical_speed_m_s": coast_sample["vertical_speed_m_s"],
        }
    return result


def evaluate_auto_smoke(result: Dict[str, Any]) -> Dict[str, Any]:
    """Return check booleans + measured facts used by both CLI and pytest."""
    samples = result["samples"]
    s0, s_end = samples[0], samples[-1]
    events_kinds = set(result.get("event_kinds") or [])
    masses = [s.get("mass_kg") for s in samples]
    props = [s.get("propellant_kg") for s in samples]
    monotonic_mass = all(isinstance(a, (int, float)) and isinstance(b, (int, float)) and b < a for a, b in zip(masses, masses[1:]))
    monotonic_prop = all(isinstance(a, (int, float)) and isinstance(b, (int, float)) and b < a for a, b in zip(props, props[1:]))

    thrust_vac = float(result["engine"]["thrust_vac"])
    isp_vac = float(result["engine"]["isp_vac"])
    burn_s = float(result["dt_core"]) * float(s_end["tick"])
    expected_prop = thrust_vac * burn_s / (isp_vac * STANDARD_GRAVITY)
    actual_prop = float(s0["propellant_kg"]) - float(s_end["propellant_kg"])
    prop_rel_err = abs(actual_prop - expected_prop) / expected_prop if expected_prop > 0 else 1.0

    cut, coast = result["cutoff"], result["coast"]
    cutoff_ok = (
        cut.get("thrust_n") in (0, 0.0)
        and cut.get("mass_flow_kg_s") in (0, 0.0)
        and not bool(cut.get("engine_active"))
    )
    no_accel = isinstance(cut.get("speed_m_s"), (int, float)) and isinstance(coast.get("speed_m_s"), (int, float)) and coast["speed_m_s"] < cut["speed_m_s"] - 1e-6
    checks = {
        "initial_wet_mass_3060": abs(float(s0["mass_kg"]) - 3060.0) < 1e-6,
        "initial_propellant_1140": abs(float(s0["propellant_kg"]) - 1140.0) < 1e-6,
        "event_engine_ignition": "EngineIgnition" in events_kinds,
        "landed_false_after_step": s_end.get("landed") is False,
        "altitude_gt_1000m": isinstance(s_end.get("altitude_m"), (int, float)) and float(s_end["altitude_m"]) > 1000.0,
        "mass_strictly_decreasing": monotonic_mass,
        "propellant_strictly_decreasing": monotonic_prop,
        "propellant_consumption_matches_isp_within_2pct": prop_rel_err < 0.02,
        "full_thrust_60000": isinstance(s_end.get("thrust_n"), (int, float)) and abs(float(s_end["thrust_n"]) - thrust_vac) < 1e-6,
        "cutoff_zero_thrust": bool(cutoff_ok),
        "speed_decreases_after_cutoff": bool(no_accel),
    }
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "measured": {
            "tick": s_end["tick"],
            "burn_time_s": burn_s,
            "altitude_m": s_end["altitude_m"],
            "vertical_speed_m_s": s_end["vertical_speed_m_s"],
            "speed_m_s": s_end["speed_m_s"],
            "mass_kg": s_end["mass_kg"],
            "propellant_kg": s_end["propellant_kg"],
            "expected_propellant_used_kg": expected_prop,
            "actual_propellant_used_kg": actual_prop,
            "propellant_relative_error": prop_rel_err,
            "mass_flow_kg_s": s_end.get("mass_flow_kg_s"),
            "thrust_n": s_end.get("thrust_n"),
            "thrust_to_weight": s_end.get("thrust_to_weight"),
            "landed": s_end.get("landed"),
            "event_kinds": sorted(events_kinds),
            "cutoff_speed_m_s": cut.get("speed_m_s"),
            "coast_speed_m_s": coast.get("speed_m_s"),
            "cutoff_vertical_speed_m_s": cut.get("vertical_speed_m_s"),
            "coast_vertical_speed_m_s": coast.get("vertical_speed_m_s"),
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    from .ui.controller import locate_engine_exe, repo_root

    p = argparse.ArgumentParser(prog="py -m pcw_ui.smoke", description="无界面自动冒烟（真实引擎）")
    p.add_argument("--exe", default=None)
    p.add_argument("--scenario", default=None)
    p.add_argument("--report", default=None, help="将完整 JSON 结果写入该路径")
    args = p.parse_args(argv)
    root = repo_root()
    exe = locate_engine_exe(args.exe, root)
    scenario = Path(args.scenario) if args.scenario else root / "scenarios" / "rocket_first_flight.json"
    res = run_auto_smoke(exe, scenario)
    ev = evaluate_auto_smoke(res)
    payload = {"result": res, "evaluation": ev}
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(ev, ensure_ascii=False, indent=2))
    return 0 if ev["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())