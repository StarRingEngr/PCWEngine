import json
import threading
import time

from pcw_ui.engine.driver import EngineDriver
from pcw_ui.model.assembly import AssemblyDocument
from pcw_ui.smoke import evaluate_auto_smoke, run_auto_smoke


def _wait(predicate, timeout=6.0, interval=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return predicate()


def test_auto_smoke_first_flight_acceptance(engine_exe, scenario_path):
    result = run_auto_smoke(engine_exe, scenario_path, source="human:pcw_ui")
    evaluation = evaluate_auto_smoke(result)
    print(json.dumps(evaluation, ensure_ascii=False, indent=2))
    assert evaluation["ok"] is True, evaluation
    checks = evaluation["checks"]
    assert checks["initial_wet_mass_3060"] and checks["initial_propellant_1140"]
    assert checks["event_engine_ignition"]
    assert checks["landed_false_after_step"]
    assert checks["altitude_gt_1000m"]
    assert checks["mass_strictly_decreasing"]
    assert checks["propellant_strictly_decreasing"]
    assert checks["propellant_consumption_matches_isp_within_2pct"]
    assert checks["full_thrust_60000"]
    assert checks["cutoff_zero_thrust"]
    assert checks["speed_decreases_after_cutoff"]
    # Report measured values as per acceptance.
    measured = evaluation["measured"]
    assert measured["tick"] == 600
    assert measured["altitude_m"] > 1000.0
    assert measured["propellant_relative_error"] < 0.02
    assert result["catalog"]["count"] == 13
    assert "EngineIgnition" in result["event_kinds"]


def test_engine_driver_live_clock_pause_resume_reset(engine_exe, scenario_path):
    doc = AssemblyDocument.from_scenario_file(scenario_path)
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
    )
    try:
        driver.start()
        assert driver.wait_first_frame(6.0), "no first frame"
        assert driver.hello_result.get("scenario_loaded") is True
        assert driver.scenario_name == "rocket_first_flight"
        assert driver.catalog_result.get("count") == 13
        first = latest()
        assert first is not None and first.generation == 0
        assert abs(float(first.derived["mass_kg"]) - 3060.0) < 1e-6
        assert float(first.derived["altitude_m"]) > 1.9

        # Pause: engine must not advance while paused, and no negative steps appear.
        driver.set_paused(True)
        paused_frame = _wait(lambda: (latest() is not None and latest().paused and latest()), 3.0)
        assert paused_frame is not None
        tick_at_pause = paused_frame.tick
        time.sleep(0.35)
        after_wait = latest()
        assert after_wait.paused is True
        assert after_wait.tick == tick_at_pause

        # Resume at 5x with full throttle; real-time driver steps the engine.
        driver.set_time_scale(5.0)
        driver.set_throttle(1.0)
        driver.set_paused(False)
        flying = _wait(
            lambda: (
                latest() is not None
                and latest().generation == 0
                and latest().tick > tick_at_pause + 5
                and float(latest().derived.get("altitude_m", 0.0) or 0.0) > 10.0
                and latest()
            ),
            6.0,
        )
        assert flying is not None, f"no ascent: {latest()}"
        assert bool(flying.derived.get("engine_active")) is True
        assert float(flying.derived.get("thrust_n", 0.0)) > 0.0
        assert float(flying.derived.get("vertical_speed_m_s", 0.0)) > 0.0
        assert bool(flying.derived.get("landed")) is False
        assert abs(float(flying.derived.get("thrust_to_weight", 0.0)) - 2.0) < 0.5

        # Pause again to freeze the clock before reset.
        driver.set_paused(True)
        frozen = _wait(lambda: (latest() is not None and latest().paused and latest()), 2.0)
        assert frozen is not None
        frozen_tick = frozen.tick
        time.sleep(0.25)
        assert latest().tick == frozen_tick

        # Reset spawns a fresh engine process from AssemblyDocument; generation bumps.
        driver.request_reset()
        assert driver.wait_generation(1, 10.0), "reset did not complete"
        fresh = _wait(lambda: (latest() is not None and latest().generation == 1 and latest()), 4.0)
        assert fresh is not None
        assert fresh.paused is False
        assert fresh.time_scale == 1.0
        assert fresh.tick <= 1
        assert abs(float(fresh.derived["mass_kg"]) - 3060.0) < 1e-6
        assert abs(float(fresh.derived["altitude_m"]) - 2.0) < 0.01
        prop = fresh.derived["resources"]["propellant"]["amount"]
        assert abs(float(prop) - 1140.0) < 1e-6
        assert bool(fresh.derived.get("engine_active")) is False
        assert not errors, errors
    finally:
        driver.stop()