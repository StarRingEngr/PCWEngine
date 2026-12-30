"""Integration tests against the real pcw-headless engine (driver layer, no Qt).

These tests prove that the UI's engine driver speaks only the core protocol with a
``pcw.craft/1`` package: handshake, derived telemetry, Stage activation driven by the stage
plan, pilot stick / attitude target commands, pause / time-scale and reset.
"""

from __future__ import annotations

import time

import pytest

from pcw_ui.engine.driver import EngineDriver
from pcw_ui.model.package import CraftPackage


class _Collector:
    def __init__(self) -> None:
        self.frames = []
        self.errors = []

    def on_frame(self, frame) -> None:
        self.frames.append(frame)

    def on_error(self, message: str) -> None:
        self.errors.append(message)

    @property
    def latest(self):
        return self.frames[-1] if self.frames else None

    def derived(self):
        latest = self.latest
        return latest.derived if latest is not None else {}

    def event_kinds(self):
        return {str(e.get("kind", "")) for f in self.frames for e in (f.events or [])}


def _wait(pred, timeout: float = 8.0, step: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if pred():
                return True
        except (KeyError, TypeError, ValueError):
            pass
        time.sleep(step)
    return False


def _engines(derived):
    return derived.get("engines") or []


def _parachutes(derived):
    return derived.get("parachutes") or []


@pytest.fixture()
def native_driver(engine_exe, native_package_path):
    pkg = CraftPackage.from_file(native_package_path)
    assert pkg.format == "pcw.craft/1"
    doc = pkg.to_document(catalog=None)
    col = _Collector()
    drv = EngineDriver(engine_exe, document=doc, on_frame=col.on_frame, on_error=col.on_error)
    drv.start()
    assert drv.wait_first_frame(12.0), "engine did not answer the handshake"
    yield drv, col
    drv.stop()


@pytest.fixture()
def legacy_driver(engine_exe, scenario_path):
    col = _Collector()
    drv = EngineDriver(engine_exe, scenario_path=scenario_path, on_frame=col.on_frame, on_error=col.on_error)
    drv.start()
    assert drv.wait_first_frame(12.0), "engine did not answer the handshake"
    yield drv, col
    drv.stop()


# ---------------------------------------------------------------------- native package handshake
def test_native_handshake_exposes_core_catalog(native_driver):
    drv, col = native_driver
    assert drv.last_error is None, drv.last_error
    assert drv.hello_result, "hello result missing"
    parts = drv.catalog_result.get("parts") or []
    assert len(parts) >= 5
    by_id = {p.get("id"): p for p in parts}
    assert "engine_chem_m2" in by_id and "fuel_tank_medium" in by_id
    assert float(by_id["engine_chem_m2"].get("nozzle_exit_radius_m", 0.0)) > 0.0
    assert isinstance(by_id["fuel_tank_medium"].get("property_schema"), list)
    # derived came straight from the core (standby on the pad)
    d = col.derived()
    for key in ("mass_kg", "clearance_m", "thrust_n", "attitude_target", "engines", "parachutes", "ambient_pressure_pa"):
        assert key in d, key
    assert float(d["mass_kg"]) > 3000.0
    assert abs(float(d["clearance_m"])) < 0.05
    assert all(not e.get("active") for e in _engines(d))
    assert not col.errors


def test_native_stage_flow_ignition_ascent_parachute_and_reset(native_driver):
    drv, col = native_driver
    d0 = col.derived()
    mass0 = float(d0["mass_kg"])

    # --- Space #1: activate next stage → ignition + liftoff
    drv.set_throttle(1.0)
    drv.queue_stage_activate()
    assert _wait(lambda: any(e.get("active") and float(e.get("thrust_n", 0.0)) > 80_000.0 for e in _engines(col.derived())), 8.0), "engine never ignited"
    d_ign = col.derived()
    thrust = float(d_ign.get("thrust_n", 0.0))
    assert thrust > 80_000.0 and float(d_ign.get("thrust_to_weight", 0.0)) > 1.0
    assert _wait(lambda: float(col.derived().get("clearance_m", 0.0)) > 0.5, 10.0), "rocket never lifted off"
    assert _wait(lambda: float(col.derived().get("mass_kg", mass0)) < mass0 - 1.0, 8.0), "propellant is not draining"
    # core reported plume inputs per engine
    e0 = _engines(col.derived())[0]
    for key in ("exit_pressure_pa", "ambient_pressure_pa", "exit_radius_m", "throttle", "propellant_kind"):
        assert key in e0, key
    assert float(e0["exit_pressure_pa"]) > 0.0 and float(e0["ambient_pressure_pa"]) > 0.0
    att = col.derived().get("attitude_target") or {}
    assert "azimuth_deg" in att and "elevation_deg" in att and "quat_body_to_frame" in att
    assert "attitude_error_deg" in col.derived() and "actuators" in col.derived()

    # --- Space #2: engine cutoff + parachute + plan completed
    drv.queue_stage_activate()
    assert _wait(lambda: any(p.get("deployed") for p in _parachutes(col.derived())), 10.0), "parachute never deployed"
    assert _wait(lambda: all(not e.get("active") for e in _engines(col.derived())), 8.0), "engine never cut off"
    p0 = next(p for p in _parachutes(col.derived()) if p.get("deployed"))
    assert float(p0.get("canopy_area_m2", 0.0)) > 0.0

    kinds = col.event_kinds()
    if "EngineCutoff" not in kinds:
        # stage events can arrive on the frame right after derived state flips; wait for the event frame
        _wait(lambda: "EngineCutoff" in col.event_kinds(), 2.0)
        kinds = col.event_kinds()
    for kind in ("EngineIgnition", "Liftoff", "EngineCutoff", "ParachuteDeployed", "StageActivated", "StagePlanCompleted"):
        assert kind in kinds, (kind, sorted(kinds))

    # --- reset: fresh generation back on the pad, engine off, chute stowed
    gen0 = drv.generation
    drv.request_reset()
    assert drv.wait_generation(gen0 + 1, 20.0), "reset did not produce a new generation"
    assert _wait(lambda: col.latest is not None and col.latest.generation == gen0 + 1 and abs(float(col.latest.derived.get("clearance_m", 9.0))) < 0.05, 8.0)
    d_reset = col.derived()
    assert not any(e.get("active") for e in _engines(d_reset))
    assert not any(p.get("deployed") for p in _parachutes(d_reset))
    assert abs(float(d_reset["mass_kg"]) - mass0) < 1e-3
    assert not col.errors, col.errors


def test_native_stick_and_attitude_target_commands(native_driver):
    drv, col = native_driver
    assert _wait(lambda: "attitude_target" in col.derived(), 5.0)
    start = col.derived()["attitude_target"]
    assert float(start["elevation_deg"]) == pytest.approx(90.0, abs=0.1)

    # W (pitch_down = +1): core lowers the elevation target (低头)
    drv.set_stick(pitch=1.0, yaw=0.0, roll=0.0)
    assert _wait(lambda: float((col.derived().get("attitude_target") or {}).get("elevation_deg", 90.0)) < 88.0, 4.0), "stick pitch=+1 did not lower elevation"
    drv.set_stick(pitch=0.0, yaw=0.0, roll=0.0)
    time.sleep(0.3)
    held = float(col.derived()["attitude_target"]["elevation_deg"])
    time.sleep(0.3)
    assert float(col.derived()["attitude_target"]["elevation_deg"]) == pytest.approx(held, abs=0.05), "target must hold after stick release"

    # explicit attitude target (what the dual-ring drag sends)
    drv.set_attitude_target(20.0, 40.0)
    assert _wait(lambda: abs(float((col.derived().get("attitude_target") or {}).get("azimuth_deg", -1.0)) - 20.0) < 1.0 and abs(float((col.derived().get("attitude_target") or {}).get("elevation_deg", -1.0)) - 40.0) < 1.0, 5.0), col.derived().get("attitude_target")

    # Q (roll_left = +1): positive roll target
    drv.set_stick(pitch=0.0, yaw=0.0, roll=1.0)
    assert _wait(lambda: float((col.derived().get("attitude_target") or {}).get("roll_deg", 0.0)) > 3.0, 4.0), col.derived().get("attitude_target")
    drv.set_stick(pitch=0.0, yaw=0.0, roll=0.0)
    assert not col.errors


def test_pause_and_time_scale_control_simulation_rate(native_driver):
    drv, col = native_driver
    # baseline tick rate at scale 1
    assert _wait(lambda: col.latest is not None, 3.0)
    t_a = col.latest.tick
    time.sleep(0.5)
    t_b = col.latest.tick
    rate1 = (t_b - t_a) / 0.5
    # dt_core = 0.05 s → 20 core ticks per wall second at scale 1 (scheduler jitter tolerated)
    assert 10.0 < rate1 < 60.0, rate1

    drv.set_time_scale(4.0)
    assert _wait(lambda: col.latest is not None and abs(col.latest.time_scale - 4.0) < 1e-9, 3.0)
    time.sleep(0.2)
    t_c = col.latest.tick
    time.sleep(0.5)
    t_d = col.latest.tick
    assert (t_d - t_c) > 1.8 * (t_b - t_a), ((t_d - t_c), (t_b - t_a))
    drv.set_time_scale(1.0)

    drv.set_paused(True)
    assert _wait(lambda: col.latest is not None and col.latest.paused, 3.0)
    time.sleep(0.25)
    t_p1 = col.latest.tick
    time.sleep(0.4)
    assert col.latest.tick == t_p1, "tick advanced while paused"
    drv.set_paused(False)
    assert _wait(lambda: col.latest.tick > t_p1, 3.0)
    assert not col.errors


# ---------------------------------------------------------------------- legacy scenario compatibility
def test_legacy_scenario_auto_runs_in_core(legacy_driver):
    drv, col = legacy_driver
    assert _wait(lambda: col.latest is not None and "thrust_n" in col.latest.derived, 3.0)
    d0 = col.derived()
    assert float(d0["mass_kg"]) > 100.0
    # legacy scenario scripts its own flight: the core advances and emits events without any UI
    # commands (this bundled scenario is a scripted touchdown on the pad)
    assert _wait(lambda: len(col.event_kinds()) > 0, 8.0), "legacy scenario emitted no events"
    assert col.event_kinds() & {"Landed", "GroundContact", "GroundImpact"}
    t0 = col.latest.tick
    assert _wait(lambda: col.latest.tick > t0 + 10, 4.0)
    d1 = col.derived()
    for key in ("attitude_target", "actuators", "engines", "parachutes", "control", "clearance_m", "mass_kg"):
        assert key in d1, key
    # sync query over the same connection still works (used for the catalog / stage plan)
    res = drv.query_sync({"query": "derived", "entity": 1}, timeout=3.0)
    assert isinstance(res, dict), res
    assert "mass_kg" in res
    assert not col.errors, col.errors