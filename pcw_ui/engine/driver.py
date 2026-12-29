"""Real-time clock driver and engine I/O worker.

``pcw-headless serve`` never advances on its own.  This driver implements the UI clock:

    ticks = floor(accumulated(actual_dt * time_scale) / dt_core)

A single background worker thread owns the engine connection: it sends ``Step {ticks}``
(merged with State / Derived / Events queries in one pcw/1 ``batch``), applies queued pilot
commands (SendInput / Pause / Resume / SetTimeScale), and publishes :class:`EngineFrame`
snapshots through a callback.  The Qt controller converts that callback into a queued Qt
signal; the render thread never waits on engine I/O.

Pause holds the accumulator remainder and never drops or creates a negative step.  Reset
terminates the subprocess and starts a fresh ``serve`` from the AssemblyDocument's
serialized scenario JSON, bumping the generation counter.
"""

from __future__ import annotations

import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .client import EngineConnection, EngineError
from .types import EngineFrame

TICK_RATE_HZ = 60.0
IDLE_WAIT_S = 0.02


class EngineDriver:
    def __init__(
        self,
        exe: str | Path,
        scenario_path: str | Path | None = None,
        document: Any = None,
        entity_id: int = 1,
        source: str = "human:pcw_ui",
        on_frame: Optional[Callable[[EngineFrame], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        dt_core: Optional[float] = None,
    ):
        self.exe = str(exe)
        self._scenario_path = Path(scenario_path) if scenario_path is not None else None
        if self._scenario_path is None and document is None:
            raise ValueError("either scenario_path or document is required")
        self._document = document
        self.entity_id = int(entity_id)
        self.source = source
        self._on_frame = on_frame
        self._on_error = on_error
        self.dt_core = float(dt_core if dt_core is not None else (getattr(document, "dt_core", 0.05) if document is not None else 0.05))
        if self.dt_core <= 0.0:
            raise ValueError("dt_core must be positive")

        self._temp_scenario: Optional[Path] = None
        self._conn: Optional[EngineConnection] = None
        self.hello_result: Dict[str, Any] = {}
        self.catalog_result: Dict[str, Any] = {}
        self.scenario_name: str = ""
        self.generation = 0

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._first_frame = threading.Event()
        self._generation_event = threading.Event()

        # Clock / control state (protected by _lock)
        self._accumulator = 0.0
        self._last_tick = 0
        self._event_query_from = 0
        self._seen_event_ids: set[int] = set()
        self._seen_tick_ids: set[tuple[int, int]] = set()
        self._desired_paused = False
        self._paused_applied = False
        self._desired_scale = 1.0
        self._scale_applied = 1.0
        self._desired_throttle: Optional[float] = None
        self._throttle_applied: Optional[float] = None
        # v2: stick axes (held keys) → SendInput.pitch/yaw/roll, always sent together with throttle
        self._stick = {"pitch": 0.0, "yaw": 0.0, "roll": 0.0}
        self._stick_applied = {"pitch": 0.0, "yaw": 0.0, "roll": 0.0}
        self._sent_axes_any = False
        # v2: attitude target coalescing (set_attitude_target)
        self._desired_attitude: Optional[Dict[str, Any]] = None
        self._attitude_applied: Optional[Dict[str, Any]] = None
        self._pending_commands: List[dict] = []
        self._query_dirty = False
        self._reset_requested = False
        self._notification_events: List[dict] = []
        self.notification_count = 0
        self.last_error: Optional[str] = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread is not None:
            return
        self._spawn_connection()
        self._thread = threading.Thread(target=self._run, name="pcw-engine-clock", daemon=True)
        self._thread.start()

    def wait_first_frame(self, timeout: float = 10.0) -> bool:
        return self._first_frame.wait(timeout)

    def wait_generation(self, generation: int, timeout: float = 15.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self.generation >= generation and self._first_frame.is_set():
                    return True
            time.sleep(0.01)
        return False

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        self._close_connection()
        if self._temp_scenario is not None:
            try:
                self._temp_scenario.unlink(missing_ok=True)
            except OSError:
                pass
            self._temp_scenario = None

    def _scenario_file_for_spawn(self) -> str:
        if self._document is not None:
            path = Path(tempfile.gettempdir()) / f"pcw_ui_scenario_{os.getpid()}_{id(self):x}.json"
            path.write_text(self._document.to_scenario_json() + "\n", encoding="utf-8")
            self._temp_scenario = path
            return str(path)
        assert self._scenario_path is not None
        return str(self._scenario_path)

    def _spawn_connection(self) -> None:
        path = self._scenario_file_for_spawn()
        conn = EngineConnection(self.exe, path, source=self.source)
        try:
            hello = conn.hello(client="pcw_ui")
            catalog = conn.part_catalog()
        except Exception:
            conn.close()
            raise
        self._conn = conn
        self.hello_result = hello
        self.catalog_result = catalog
        self.scenario_name = str(hello.get("scenario") or "")

    def _close_connection(self) -> None:
        conn = self._conn
        self._conn = None
        if conn is not None:
            conn.close()

    # ------------------------------------------------------------------ thread-safe UI controls
    def set_paused(self, paused: bool) -> None:
        with self._cond:
            self._desired_paused = bool(paused)
            self._query_dirty = True
            self._cond.notify_all()

    def toggle_pause(self) -> bool:
        with self._cond:
            self._desired_paused = not self._desired_paused
            self._query_dirty = True
            self._cond.notify_all()
            return self._desired_paused

    def set_time_scale(self, scale: float) -> None:
        scale = float(scale)
        if not math.isfinite(scale) or scale <= 0.0:
            raise ValueError("time scale must be positive")
        with self._cond:
            self._desired_scale = scale
            self._query_dirty = True
            self._cond.notify_all()

    def set_throttle(self, throttle: float) -> None:
        throttle = float(throttle)
        if not math.isfinite(throttle):
            raise ValueError("throttle must be finite")
        throttle = max(0.0, min(1.0, throttle))
        with self._cond:
            self._desired_throttle = throttle
            self._query_dirty = True
            self._cond.notify_all()

    def nudge_throttle(self, delta: float) -> float:
        with self._cond:
            base = self._desired_throttle
            if base is None:
                base = self._throttle_applied if self._throttle_applied is not None else 0.0
            new = max(0.0, min(1.0, round(base + float(delta), 4)))
            self._desired_throttle = new
            self._query_dirty = True
            self._cond.notify_all()
            return new

    def request_reset(self) -> None:
        with self._cond:
            self._reset_requested = True
            self._cond.notify_all()

    # ------------------------------------------------------------------ v2 pilot commands
    def set_stick(self, pitch: Optional[float] = None, yaw: Optional[float] = None, roll: Optional[float] = None, throttle: Optional[float] = None) -> None:
        """Thread-safe: update held stick axes (-1..1) and/or throttle (0..1)."""
        with self._cond:
            changed = False
            if throttle is not None:
                th = max(0.0, min(1.0, float(throttle)))
                if self._desired_throttle is None or abs(th - self._desired_throttle) > 1e-12:
                    self._desired_throttle = th
                    changed = True
            for axis, val in (("pitch", pitch), ("yaw", yaw), ("roll", roll)):
                if val is not None:
                    v = max(-1.0, min(1.0, float(val)))
                    if abs(v - self._stick[axis]) > 1e-9:
                        self._stick[axis] = v
                        changed = True
            if changed:
                self._query_dirty = True
                self._cond.notify_all()

    def set_stick_values(self, stick: Dict[str, float]) -> None:
        self.set_stick(pitch=stick.get("pitch"), yaw=stick.get("yaw"), roll=stick.get("roll"))

    def queue_stage_activate(self) -> None:
        with self._cond:
            self._pending_commands.append({"command": "activate_next_stage", "entity": self.entity_id})
            self._query_dirty = True
            self._cond.notify_all()

    def set_attitude_target(self, azimuth_deg: float, elevation_deg: float, roll_deg: Optional[float] = None) -> None:
        """Thread-safe: coalesced into at most one set_attitude_target per exchange."""
        with self._cond:
            self._desired_attitude = {
                "command": "set_attitude_target",
                "entity": self.entity_id,
                "frame": "local_enu",
                "azimuth_deg": float(azimuth_deg),
                "elevation_deg": float(elevation_deg),
                "roll_deg": None if roll_deg is None else float(roll_deg),
            }
            self._query_dirty = True
            self._cond.notify_all()

    def query_sync(self, query: Dict[str, Any], timeout: float = 3.0) -> Optional[Dict[str, Any]]:
        """Blocking read-only query on the worker connection (serialised with frame exchange)."""
        deadline = time.monotonic() + max(0.1, float(timeout))
        if not self._lock.acquire(timeout=max(0.1, deadline - time.monotonic())):
            return None
        try:
            conn = self._conn
            if conn is None:
                return None
            try:
                items = conn.batch([{"op": "query", "query": dict(query)}], source=self.source)
            except Exception:
                return None
            if not isinstance(items, list) or not items:
                return None
            item = items[0]
            if not isinstance(item, dict) or not item.get("ok"):
                return None
            res = item.get("result")
            return res if isinstance(res, dict) else None
        finally:
            self._lock.release()

    def snapshot_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "paused": self._desired_paused,
                "time_scale": self._desired_scale,
                "generation": self.generation,
                "last_tick": self._last_tick,
            }

    # ------------------------------------------------------------------ worker loop
    def _report_error(self, message: str) -> None:
        self.last_error = message
        if self._on_error is not None:
            try:
                self._on_error(message)
            except Exception:
                pass

    def _run(self) -> None:
        last_time = time.monotonic()
        previous_paused = False
        try:
            self._exchange(ticks=0, commands=[], initial=True)
        except Exception as exc:  # pragma: no cover - initial failure is reported
            self._report_error(str(exc))
        frame_interval = 1.0 / TICK_RATE_HZ
        while not self._stop.is_set():
            with self._cond:
                if not (self._query_dirty or self._reset_requested):
                    self._cond.wait(timeout=IDLE_WAIT_S if self._desired_paused else frame_interval)
                if self._stop.is_set():
                    break
                reset_now = self._reset_requested
                self._reset_requested = False
            if reset_now:
                try:
                    self._do_reset()
                    last_time = time.monotonic()
                    previous_paused = False
                except Exception as exc:
                    self._report_error(f"重置失败: {exc}")
                    time.sleep(0.2)
                continue

            now = time.monotonic()
            dt = max(0.0, now - last_time)
            last_time = now

            with self._cond:
                paused = self._desired_paused
                scale = self._desired_scale
                commands, query_dirty = self._collect_commands_locked()
                if paused:
                    # Do not accumulate while paused; preserve remainder for resume.
                    ticks = 0
                else:
                    if previous_paused:
                        # Do not count paused wall time as simulation time.
                        dt = 0.0
                    self._accumulator += dt * scale
                    ticks = int(math.floor(self._accumulator / self.dt_core + 1e-9))
                    if ticks < 0:
                        ticks = 0
                    self._accumulator -= ticks * self.dt_core
                    if self._accumulator < 0.0 and self._accumulator > -1e-9:
                        self._accumulator = 0.0
                interp_fraction = 0.0 if paused else max(0.0, min(1.0, self._accumulator / self.dt_core))
            previous_paused = paused

            if ticks == 0 and not commands and not query_dirty:
                continue
            try:
                self._exchange(ticks=ticks, commands=commands, initial=False, interp_fraction=interp_fraction)
            except EngineError as exc:
                self._report_error(str(exc))
                if exc.code in {"engine_closed", "engine_exited", "engine_write_failed"}:
                    # Give the user a moment and keep the UI alive; reset respawns the engine.
                    time.sleep(0.2)
                else:
                    time.sleep(0.02)
            except Exception as exc:
                self._report_error(str(exc))
                time.sleep(0.05)

    def _collect_commands_locked(self) -> tuple[List[dict], bool]:
        commands: List[dict] = []
        if self._desired_paused != self._paused_applied:
            commands.append({"command": "pause" if self._desired_paused else "resume"})
            self._paused_applied = self._desired_paused
        if abs(self._desired_scale - self._scale_applied) > 1e-12:
            commands.append({"command": "set_time_scale", "scale": self._desired_scale})
            self._scale_applied = self._desired_scale
        # stick / throttle: send the complete held-input state whenever any axis changed
        stick_changed = any(abs(self._stick[a] - self._stick_applied[a]) > 1e-12 for a in ("pitch", "yaw", "roll"))
        thr_changed = self._desired_throttle is not None and (
            self._throttle_applied is None or abs(self._desired_throttle - self._throttle_applied) > 1e-12
        )
        if stick_changed or thr_changed:
            payload: Dict[str, Any] = {"command": "send_input", "entity": self.entity_id}
            thr = self._desired_throttle if self._desired_throttle is not None else (self._throttle_applied if self._throttle_applied is not None else 0.0)
            payload["throttle"] = thr
            if thr_changed:
                self._throttle_applied = thr
            if stick_changed or self._sent_axes_any:
                for a in ("pitch", "yaw", "roll"):
                    payload[a] = self._stick[a]
                    self._stick_applied[a] = self._stick[a]
                self._sent_axes_any = any(abs(self._stick[a]) > 1e-12 for a in ("pitch", "yaw", "roll"))
            commands.append(payload)
        # queued one-shot commands (activate_next_stage)
        if self._pending_commands:
            commands.extend(self._pending_commands)
            self._pending_commands.clear()
        # attitude target (coalesced latest value)
        if self._desired_attitude is not None and self._desired_attitude != self._attitude_applied:
            commands.append(dict(self._desired_attitude))
            self._attitude_applied = dict(self._desired_attitude)
        dirty = self._query_dirty
        self._query_dirty = False
        return commands, dirty

    def _apply_batch_results(self, items: List[dict]) -> None:
        for idx, item in enumerate(items):
            if not item.get("ok"):
                err = item.get("error") or {}
                raise EngineError(
                    str(err.get("code", "engine_error")),
                    f"batch op {idx} failed: {err.get('message', '')}",
                    err.get("hint"),
                    item,
                )

    def _exchange(self, ticks: int, commands: List[dict], initial: bool, interp_fraction: float = 0.0) -> None:
        conn = self._conn
        if conn is None:
            raise EngineError("engine_closed", "no engine connection")
        with self._lock:
            old_tick = self._last_tick
            event_from = 0 if initial else self._event_query_from
        ops: List[dict] = []
        for cmd in commands:
            ops.append({"op": "command", "command": cmd})
        step_index = None
        if ticks > 0:
            step_index = len(ops)
            ops.append({"op": "command", "command": {"command": "step", "ticks": int(ticks)}})
        state_index = len(ops)
        ops.append({"op": "query", "query": {"query": "state", "entity": self.entity_id}})
        derived_index = len(ops)
        ops.append({"op": "query", "query": {"query": "derived", "entity": self.entity_id}})
        want_events = initial or ticks > 0
        events_index = None
        if want_events:
            events_index = len(ops)
            ops.append({"op": "query", "query": {"query": "events", "from_tick": event_from}})

        t0 = time.perf_counter()
        if len(ops) == 1:
            # Edge case: only one op -> still use batch for uniform response parsing.
            pass
        items = conn.batch(ops, source=self.source)
        if len(items) != len(ops):
            raise EngineError("protocol_error", f"batch returned {len(items)} results for {len(ops)} ops")
        self._apply_batch_results(items)

        tick = old_tick
        if step_index is not None:
            tick = int(items[step_index]["result"].get("tick", tick))
        elif initial:
            tick = 0
        state = items[state_index]["result"] if isinstance(items[state_index].get("result"), dict) else {}
        derived = items[derived_index]["result"] if isinstance(items[derived_index].get("result"), dict) else {}
        raw_events: List[dict] = []
        if events_index is not None:
            res = items[events_index].get("result") or {}
            maybe = res.get("events") if isinstance(res, dict) else None
            if isinstance(maybe, list):
                raw_events = maybe

        # Merge pull events with pushed notifications, deduplicated by event id.
        notifications = conn.pop_notifications()
        if notifications:
            self.notification_count += len(notifications)
        new_events: List[dict] = []
        with self._lock:
            for ev in raw_events + notifications:
                if not isinstance(ev, dict):
                    continue
                eid = ev.get("id")
                key = None
                if isinstance(eid, int):
                    key = ("id", eid)
                elif "tick" in ev and "kind" in ev:
                    key = (int(ev.get("tick", 0)), str(ev.get("kind", "")))  # type: ignore[assignment]
                if key is not None:
                    if key in self._seen_event_ids:
                        continue
                    self._seen_event_ids.add(key)
                new_events.append(ev)
            new_events.sort(key=lambda e: (int(e.get("id", 0) or 0), int(e.get("tick", 0) or 0)))
            self._last_tick = tick
            self._event_query_from = tick + 1
            accumulation_fraction = interp_fraction
            with self._cond:
                paused = self._desired_paused
                scale = self._desired_scale
                accumulation_fraction = 0.0 if paused else max(0.0, min(1.0, self._accumulator / self.dt_core))
        rtt_ms = (time.perf_counter() - t0) * 1000.0
        frame = EngineFrame(
            generation=self.generation,
            tick=tick,
            coord_time_s=float(derived.get("coordinate_time_s", tick * self.dt_core) or 0.0),
            dt_core=self.dt_core,
            time_scale=scale,
            paused=paused,
            state=state,
            derived=derived,
            events=new_events,
            ticks_advanced=ticks,
            interp_fraction=accumulation_fraction,
            wall_time=time.monotonic(),
            rtt_ms=rtt_ms,
            notification_events=notifications,
        )
        self._first_frame.set()
        self._generation_event.set()
        if self._on_frame is not None:
            try:
                self._on_frame(frame)
            except Exception as exc:  # callback bug should not kill the clock thread silently
                self._report_error(f"frame callback error: {exc}")

    def _do_reset(self) -> None:
        self._close_connection()
        with self._cond:
            self.generation += 1
            self._accumulator = 0.0
            self._last_tick = 0
            self._event_query_from = 0
            self._seen_event_ids.clear()
            self._seen_tick_ids.clear()
            self._desired_paused = False
            self._paused_applied = False
            self._desired_scale = 1.0
            self._scale_applied = 1.0
            self._desired_throttle = None
            self._throttle_applied = None
            self._stick = {"pitch": 0.0, "yaw": 0.0, "roll": 0.0}
            self._stick_applied = {"pitch": 0.0, "yaw": 0.0, "roll": 0.0}
            self._sent_axes_any = False
            self._desired_attitude = None
            self._attitude_applied = None
            self._pending_commands.clear()
            self._query_dirty = False
            self._first_frame.clear()
            self._generation_event.clear()
        self._spawn_connection()
        self._exchange(ticks=0, commands=[], initial=True)