"""Pure-Python tests for RenderClock / PoseTimeline (no Qt, no engine process)."""

from __future__ import annotations

import math

import pytest

from pcw_ui.render.camera import OrbitCamera
from pcw_ui.render.timeline import (
    PoseSample,
    PoseTimeline,
    RenderClock,
    quat_rotate_vec,
    quat_slerp,
)


def _s(t, pos, quat=(1.0, 0.0, 0.0, 0.0), vel=(0.0, 0.0, 0.0), ang_vel=(0.0, 0.0, 0.0), tick=0):
    return PoseSample(sim_time=t, pos=pos, quat=quat, vel=vel, ang_vel=ang_vel, tick=tick)


# ---------------------------------------------------------------------- ingest / ring buffer
def test_empty_timeline_evaluates_to_none():
    tl = PoseTimeline()
    assert tl.empty and len(tl) == 0
    assert tl.evaluate(0.0) is None
    assert tl.latest is None and tl.latest_time is None


def test_capacity_keeps_most_recent_samples():
    tl = PoseTimeline(dt_core=0.05, capacity=4)
    for i in range(7):
        tl.push(_s(i * 0.05, (float(i), 0.0, 0.0)))
    assert len(tl) == 4
    assert tl.earliest.sim_time == pytest.approx(0.15)
    assert tl.latest.sim_time == pytest.approx(0.30)


def test_duplicate_timestamp_replaces_sample():
    tl = PoseTimeline()
    tl.push(_s(0.0, (0.0, 0.0, 0.0)))
    tl.push(_s(0.05, (1.0, 0.0, 0.0)))
    tl.push(_s(0.05, (2.0, 0.0, 0.0)))
    assert len(tl) == 2
    assert tl.latest.pos == (2.0, 0.0, 0.0)


def test_invalid_samples_are_dropped():
    tl = PoseTimeline()
    tl.push(PoseSample(sim_time=float("nan"), pos=(0.0, 0.0, 0.0), quat=(1.0, 0.0, 0.0, 0.0)))
    tl.push(_s(0.0, (float("inf"), 0.0, 0.0)))
    tl.push(PoseSample(sim_time=0.0, pos=(0.0, 0.0, 0.0), quat=(float("nan"), 0.0, 0.0, 0.0)))
    assert tl.empty


def test_time_rewind_resets_timeline_and_bumps_generation():
    tl = PoseTimeline()
    tl.push(_s(0.5, (1.0, 0.0, 0.0)))
    tl.push(_s(0.55, (1.1, 0.0, 0.0)))
    gen = tl.generation
    tl.push(_s(0.0, (0.0, 0.0, 0.0), tick=0))
    assert tl.generation == gen + 1
    assert len(tl) == 1 and tl.latest.pos == (0.0, 0.0, 0.0)


def test_clear_resets_samples():
    tl = PoseTimeline()
    tl.push(_s(0.0, (0.0, 0.0, 0.0)))
    gen = tl.generation
    tl.clear()
    assert tl.empty and tl.generation == gen + 1


# ---------------------------------------------------------------------- evaluation
def test_constant_velocity_is_reproduced_exactly_by_hermite():
    tl = PoseTimeline(dt_core=0.05)
    tl.push(_s(0.0, (0.0, 0.0, 0.0), vel=(0.0, 50.0, 0.0)))
    tl.push(_s(0.05, (0.0, 2.5, 0.0), vel=(0.0, 50.0, 0.0)))
    for k in range(1, 20):
        t = 0.05 * k / 20.0
        pose = tl.evaluate(t)
        assert pose is not None and not pose.stale
        assert pose.pos[1] == pytest.approx(50.0 * t, abs=1e-9)


def test_constant_acceleration_is_reproduced_exactly_when_velocities_present():
    a = 6.5
    tl = PoseTimeline(dt_core=0.05)
    for i in range(4):
        t = i * 0.05
        tl.push(_s(t, (0.0, 0.5 * a * t * t, 0.0), vel=(0.0, a * t, 0.0)))
    for k in range(0, 21):
        t = 0.15 * k / 20.0
        pose = tl.evaluate(t)
        assert pose.pos[1] == pytest.approx(0.5 * a * t * t, abs=1e-9)


def test_zero_velocity_snapshots_interpolate_monotonically_without_jump():
    tl = PoseTimeline(dt_core=0.05)
    tl.push(_s(0.0, (0.0, 0.0, 0.0)))
    tl.push(_s(0.05, (0.0, 1.0, 0.0)))
    ys = [tl.evaluate(0.05 * k / 10.0).pos[1] for k in range(0, 11)]
    assert ys[0] == 0.0 and ys[-1] == pytest.approx(1.0)
    assert all(b >= a for a, b in zip(ys, ys[1:]))
    assert ys[5] == pytest.approx(0.5, abs=1e-9)


def test_evaluate_before_earliest_holds_oldest_sample():
    tl = PoseTimeline()
    tl.push(_s(1.0, (3.0, 4.0, 5.0)))
    tl.push(_s(1.05, (4.0, 4.0, 5.0)))
    pose = tl.evaluate(0.5)
    assert pose.pos == (3.0, 4.0, 5.0) and not pose.stale


def test_short_extrapolation_uses_velocity_and_flags_extrapolated():
    tl = PoseTimeline(dt_core=0.05, max_extrapolation=1.0)
    tl.push(_s(0.0, (0.0, 0.0, 0.0), vel=(0.0, 60.0, 0.0)))
    pose = tl.evaluate(0.025)
    assert pose.extrapolated and not pose.stale
    assert pose.pos[1] == pytest.approx(60.0 * 0.025, abs=1e-9)


def test_long_gap_holds_last_pose_and_marks_stale():
    tl = PoseTimeline(dt_core=0.05, max_extrapolation=1.0)
    tl.push(_s(0.0, (0.0, 0.0, 0.0), vel=(0.0, 60.0, 0.0)))
    tl.push(_s(0.05, (0.0, 3.0, 0.0), vel=(0.0, 60.0, 0.0)))
    pose = tl.evaluate(0.5)  # 0.45 s gap = 9 * dt_core
    assert pose.stale and not pose.extrapolated
    assert pose.pos == (0.0, 3.0, 0.0)  # held, never jumps
    assert pose.sim_time == pytest.approx(0.05)


def test_angular_velocity_extrapolation_rotates_quaternion():
    tl = PoseTimeline(dt_core=0.05)
    ang = (0.0, 0.0, math.radians(90.0))  # 90 deg/s about +Z
    tl.push(_s(0.0, (0.0, 0.0, 0.0), ang_vel=ang))
    pose = tl.evaluate(0.02)  # 1.8 deg
    v = quat_rotate_vec(pose.quat, (1.0, 0.0, 0.0))
    assert math.degrees(math.atan2(v[1], v[0])) == pytest.approx(1.8, abs=1e-6)


# ---------------------------------------------------------------------- slerp
def test_quat_slerp_midpoint_and_rotation():
    q0 = (1.0, 0.0, 0.0, 0.0)
    half = math.radians(45.0)
    q1 = (math.cos(half), 0.0, 0.0, math.sin(half))  # +90 deg about Z
    qm = quat_slerp(q0, q1, 0.5)
    v = quat_rotate_vec(qm, (1.0, 0.0, 0.0))
    assert math.degrees(math.atan2(v[1], v[0])) == pytest.approx(45.0, abs=1e-9)
    assert quat_slerp(q0, q1, 0.0)[0] == pytest.approx(1.0)
    q_end = quat_slerp(q0, q1, 1.0)
    v_end = quat_rotate_vec(q_end, (1.0, 0.0, 0.0))
    assert math.degrees(math.atan2(v_end[1], v_end[0])) == pytest.approx(90.0, abs=1e-6)


def test_quat_slerp_takes_shortest_arc_for_negated_quaternion():
    q0 = (1.0, 0.0, 0.0, 0.0)
    half = math.radians(10.0)
    q1 = (math.cos(half), 0.0, 0.0, math.sin(half))  # 20 deg about Z
    qm_a = quat_slerp(q0, q1, 0.5)
    qm_b = quat_slerp(q0, tuple(-c for c in q1), 0.5)
    v_a = quat_rotate_vec(qm_a, (1.0, 0.0, 0.0))
    v_b = quat_rotate_vec(qm_b, (1.0, 0.0, 0.0))
    assert math.degrees(math.atan2(v_a[1], v_a[0])) == pytest.approx(10.0, abs=1e-6)
    assert math.degrees(math.atan2(v_b[1], v_b[0])) == pytest.approx(10.0, abs=1e-6)


def test_quat_slerp_clamps_fraction_and_normalises():
    q0 = (1.0, 0.0, 0.0, 0.0)
    q1 = (0.0, 1.0, 0.0, 0.0)
    for s in (-1.0, 0.0, 0.5, 1.0, 2.0):
        q = quat_slerp(q0, q1, s)
        assert math.sqrt(sum(c * c for c in q)) == pytest.approx(1.0, abs=1e-12)


# ---------------------------------------------------------------------- RenderClock
def test_render_clock_advances_at_time_scale_and_freezes_when_paused():
    clk = RenderClock(dt_core=0.05)
    clk.seed(0.0)
    assert clk.advance(0.016, 2.0, False) == pytest.approx(0.032)
    assert clk.advance(0.016, 5.0, False) == pytest.approx(0.032 + 0.08)
    t_before = clk.render_time
    assert clk.advance(0.5, 1.0, True) == t_before  # paused: frozen
    assert clk.advance(0.0, 1.0, False) == t_before
    assert clk.advance(float("nan"), 1.0, False) == t_before


def test_render_clock_clamps_huge_frame_hitch():
    clk = RenderClock()
    clk.seed(0.0)
    clk.advance(10.0, 1.0, False)
    assert clk.render_time == pytest.approx(0.25)


def test_render_clock_clamp_to_snaps_on_first_seed_and_on_long_gap():
    tl = PoseTimeline(dt_core=0.05)
    for i in range(4):
        tl.push(_s(i * 0.05, (0.0, float(i), 0.0)))
    clk = RenderClock(dt_core=0.05)
    clk.clamp_to(tl)
    assert clk.render_time == pytest.approx(0.15)  # seeded at latest
    # advancing inside the window is untouched
    clk.seed(0.05)
    clk.render_time = 0.07
    clk.clamp_to(tl)
    assert clk.render_time == pytest.approx(0.07)
    # far behind: snap to earliest
    clk.render_time = -1.0
    clk.clamp_to(tl)
    assert clk.render_time == pytest.approx(0.0)
    # far ahead (stalled consumer): snap to latest instead of extrapolating forever
    clk.render_time = latest = 5.0
    clk.clamp_to(tl)
    assert clk.render_time == pytest.approx(0.15) and latest == 5.0


# ---------------------------------------------------------------------- end-to-end: 20 Hz → 60 Hz
def _synthetic_run(dt_core: float = 0.05, fps: float = 60.0, duration_s: float = 3.0):
    """50 m/s constant + 6.5 m/s² boost segment; returns evaluated positions."""
    boost_at, boost_a = 0.5, 6.5

    def pos(t):
        y = 50.0 * t
        if t > boost_at:
            y += 0.5 * boost_a * (t - boost_at) ** 2
        return (0.0, y, 0.0)

    def vel(t):
        return (0.0, 50.0 + (boost_a * (t - boost_at) if t > boost_at else 0.0), 0.0)

    tl = PoseTimeline(dt_core=dt_core, capacity=8, max_extrapolation=1.0)
    clk = RenderClock(dt_core=dt_core)
    clk.seed(0.0)
    n = int(round(duration_s * fps))
    next_snap = 0
    out = []
    for i in range(n):
        t_wall = i / fps
        while next_snap * dt_core <= t_wall + 1e-9:
            ts = next_snap * dt_core
            tl.push(_s(ts, pos(ts), vel=vel(ts), tick=next_snap))
            next_snap += 1
        if i > 0:
            clk.advance(1.0 / fps, 1.0, False)
        clk.clamp_to(tl)
        pose = tl.evaluate(clk.render_time)
        out.append((clk.render_time, pose, pos(clk.render_time), vel(clk.render_time)))
    return out


def test_20hz_to_60hz_positions_are_continuous_without_steps_or_repeated_frames():
    rows = _synthetic_run()
    ys = [r[1].pos[1] for r in rows]
    steps = [b - a for a, b in zip(ys, ys[1:])]
    assert all(s > 0.0 for s in steps), "no duplicate / frozen frames at 60 Hz"
    # 60 Hz step at v>=50 m/s is >= 0.83 m; never a 20 Hz-sized 2.5 m staircase inside coasting
    coast_steps = [s for (_, _, _, v), s in zip(rows, steps) if v[1] < 52.0][:20]
    assert coast_steps and max(coast_steps) < 1.05 and min(coast_steps) > 0.70
    # second difference of position is tiny (smooth acceleration, no staircase)
    d2 = [abs(ys[i + 1] - 2 * ys[i] + ys[i - 1]) for i in range(1, len(ys) - 1)]
    assert max(d2) < 0.02
    # evaluated pose never lags the truth by more than a few millimetres
    err = [abs(r[1].pos[1] - r[2][1]) for r in rows]
    assert max(err) < 0.01
    assert not any(r[1].stale for r in rows)


def test_projected_anchor_is_rock_solid_under_fixed_camera():
    cam = OrbitCamera()
    cam.width, cam.height = 1600, 1000
    cam.tgt_yaw, cam.cur_yaw = 32.0, 32.0
    cam.tgt_pitch, cam.cur_pitch = 10.5, 10.5
    cam.tgt_dist, cam.cur_dist = 21.67, 21.67
    cam.fov = 42.0
    cam.shake_enabled = False
    cam.snap()
    xs, ys = [], []
    for _t, pose, _truth, _v in _synthetic_run():
        cam.update(1.0 / 60.0, pose.pos, pose.quat)
        px = cam.project(pos_add(pose.pos, (0.0, 2.2, 0.0)))
        assert px is not None
        xs.append(px[0])
        ys.append(px[1])
    # rigid follow camera keeps the anchor at exactly the same pixel every frame
    assert (max(xs) - min(xs)) < 0.5 and (max(ys) - min(ys)) < 0.5


def pos_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])