"""Live engine tests through ``pcw_ui.engine.driver.EngineDriver`` (requires the core exe)."""

from __future__ import annotations

import threading
import time

from pcw_ui.engine.driver import EngineDriver
from pcw_ui.model.package import CraftPackage


def _wait(predicate, timeout=6.0, interval=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return predicate()


def _derived(frame):
    return frame.derived or {}


def test_driver_runs_legacy_scenario_pause_throttle_cutoff_reset(engine_exe, scenario_path):
    doc = CraftPackage.from_file(scenario_path).to_document(None, entity_id=1)
    frames = []
    errors = []
    lock = threading.Lock()

    def on_frame(frame):
        with lock:
            frames.append(frame)

    def on_error(message):
        with lock:
            errors.append(message)

    def latest():
        with lock:
            return frames[-1] if frames else None

    driver = EngineDriver(
        engine_exe,
        document=doc,
        entity_id=1,
        source="human:pcw_ui",
        on_frame=on_frame,
        on_error=on_error,
        dt_core=doc.dt_core,
    )
    try:
        driver.start()
        assert driver.wait_first_frame(8.0), f"no first frame: {driver.last_error}"
        assert driver.scenario_name == "rocket_first_flight"
        first = latest()
        assert first is not None and first.generation == 0
        mass0 = float(_derived(first)["mass_kg"])
        assert abs(mass0 - 3060.0) < 1.0

        # Pause freezes the tick.
        driver.set_paused(True)
        paused = _wait(lambda: (latest() is not None and latest().paused and latest()), 3.0)
        assert paused is not None
        tick = paused.tick
        time.sleep(0.35)
        assert latest().tick == tick

        # Resume at full throttle: engine burns, climbs and loses mass.
        driver.set_throttle(1.0)
        driver.set_paused(False)
        flying = _wait(
            lambda: (
                latest() is not None
                and latest().generation == 0
                and latest().tick > tick + 5
                and float(_derived(latest()).get("vertical_speed_m_s", 0.0) or 0.0) > 0.5
                and latest()
            ),
            8.0,
        )
        assert flying is not None, f"no ascent: {latest()}"
        d = _derived(flying)
        assert bool(d.get("engine_active")) is True
        assert float(d.get("thrust_n", 0.0)) > 0.0
        assert float(d.get("mass_kg", mass0)) < mass0 - 1.0

        # Throttle zero -> engine off, thrust zero.
        driver.set_throttle(0.0)
        cutoff = _wait(
            lambda: (latest() is not None and bool(_derived(latest()).get("engine_active")) is False and latest()),
            5.0,
        )
        assert cutoff is not None
        assert float(_derived(cutoff).get("thrust_n", 0.0) or 0.0) == 0.0

        # Reset spawns a fresh engine process and bumps the generation.
        driver.request_reset()
        assert driver.wait_generation(1, 12.0), "reset did not complete"
        fresh = _wait(lambda: (latest() is not None and latest().generation == 1 and latest()), 4.0)
        assert fresh is not None
        assert fresh.tick <= 1
        assert abs(float(_derived(fresh)["mass_kg"]) - mass0) < 1.0
        assert bool(_derived(fresh).get("engine_active")) is False
        assert not errors, errors
    finally:
        driver.stop()


def test_driver_runs_native_craft_package(native_package_path, engine_exe):
    doc = CraftPackage.from_file(native_package_path).to_document(None, entity_id=1)
    frames = []
    lock = threading.Lock()

    def on_frame(frame):
        with lock:
            frames.append(frame)

    def latest():
        with lock:
            return frames[-1] if frames else None

    driver = EngineDriver(
        engine_exe,
        document=doc,
        entity_id=1,
        source="human:pcw_ui",
        on_frame=on_frame,
        dt_core=doc.dt_core,
    )
    try:
        driver.start()
        assert driver.wait_first_frame(8.0), f"no first frame: {driver.last_error}"
        first = latest()
        assert first is not None
        d = _derived(first)
        # the native package weighs ~11,963 kg wet including propellant
        assert float(d["mass_kg"]) > 10_000.0
        # clearance above the pad starts at ~0 and the vehicle is not flying yet
        clr = d.get("clearance_m")
        assert clr is not None and abs(float(clr)) < 0.05
        assert bool(d.get("engine_active")) is False
        assert driver.catalog_result.get("count", 0) > 0
    finally:
        driver.stop()