//! Verification benchmarks (10_Verification.md, items 1–8). Each benchmark is executable,
//! reproducible and produces a machine-readable result with draft thresholds.

use crate::scenarios::*;
use pcw_core::command::Command;
use pcw_core::event::{kinds, SimEvent};
use pcw_core::integrator::{dopri5_integrate, kepler_propagate};
use pcw_core::math::Vec3;
use pcw_core::physics::{C, C_LIMIT};
use pcw_core::recorder::replay_recording;
use pcw_core::simulation::Simulation;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::time::Instant;

pub const DRAFT_THRESHOLD_STATUS: &str = "draft — pending human sign-off (10_Verification)";

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct BenchResult {
    pub id: u32,
    pub code: String,
    pub name: String,
    pub metric: String,
    pub value: f64,
    pub unit: String,
    pub threshold: f64,
    pub comparator: String,
    pub threshold_status: String,
    pub passed: bool,
    pub details: Value,
    pub duration_ms: f64,
}

fn result(
    id: u32,
    code: &str,
    name: &str,
    metric: &str,
    value: f64,
    unit: &str,
    threshold: f64,
    comparator: &str,
    passed: bool,
    details: Value,
    duration_ms: f64,
) -> BenchResult {
    BenchResult {
        id,
        code: code.to_string(),
        name: name.to_string(),
        metric: metric.to_string(),
        value,
        unit: unit.to_string(),
        threshold,
        comparator: comparator.to_string(),
        threshold_status: DRAFT_THRESHOLD_STATUS.to_string(),
        passed,
        details,
        duration_ms,
    }
}

fn err_bench(id: u32, code: &str, name: &str, msg: String, start: Instant) -> BenchResult {
    result(
        id,
        code,
        name,
        "error",
        f64::NAN,
        "-",
        0.0,
        "n/a",
        false,
        json!({"error": msg}),
        start.elapsed().as_secs_f64() * 1000.0,
    )
}

// ---------------------------------------------------------------------------- B1

pub fn bench_orbit_24h() -> BenchResult {
    let start = Instant::now();
    let name = "轨道传播 24h";
    let run = || -> Result<BenchResult, String> {
        let sc = orbit_24h_scenario();
        let mut sim = Simulation::new(&sc)?;
        let (r0, v0) = {
            let e = sim.world.state.get(1).ok_or("entity 1 missing")?;
            (e.frame_pos(), e.body.vel)
        };
        let duration = 86_400.0;
        let ticks = (duration / sc.dt_core).round() as u64;
        sim.advance(ticks)?;
        let e = sim.world.state.get(1).ok_or("entity 1 missing")?;
        let r_meas = e.frame_pos();
        let v_meas = e.body.vel;
        let (r_ref, v_ref) = kepler_propagate(r0, v0, MU_EARTH, duration)?;
        let err_m = (r_meas - r_ref).norm();
        let radius = r0.norm();
        let rel = err_m / radius;
        let passed = rel.is_finite() && rel < 0.01;
        Ok(result(
            1,
            "B1",
            name,
            "position_error / orbital_radius",
            rel,
            "ratio",
            0.01,
            "<",
            passed,
            json!({
                "error_m": err_m,
                "orbital_radius_m": radius,
                "ticks": ticks,
                "dt_core_s": sc.dt_core,
                "measured_position_m": r_meas.to_array(),
                "reference_position_m": r_ref.to_array(),
                "velocity_error_m_s": (v_meas - v_ref).norm(),
                "note": "reference: analytic Kepler two-body propagation",
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(1, "B1", name, e, start))
}

// ---------------------------------------------------------------------------- B2

const RE_RHO0: f64 = 1.225;
const RE_H: f64 = 7200.0;
const RE_TOP: f64 = 200_000.0;
const RE_BETA: f64 = 300.0;
const RE_SPEED: f64 = 7800.0;

fn reentry_rhs(y: &[f64]) -> Vec<f64> {
    let r = Vec3::new(y[0], y[1], y[2]);
    let v = Vec3::new(y[3], y[4], y[5]);
    let rn = r.norm();
    let h = rn - R_EARTH;
    let rho = if h < 0.0 {
        RE_RHO0
    } else if h > RE_TOP {
        0.0
    } else {
        RE_RHO0 * (-h / RE_H).exp()
    };
    let speed = v.norm();
    let a_drag = v * (-0.5 * rho / RE_BETA * speed);
    let a_grav = r * (-MU_EARTH / (rn * rn * rn));
    vec![
        v.x,
        v.y,
        v.z,
        a_grav.x + a_drag.x,
        a_grav.y + a_drag.y,
        a_grav.z + a_drag.z,
    ]
}

/// Continuous reference trajectory with DOPRI5 to the exact ground crossing r = R_EARTH.
fn reference_reentry() -> Result<(Vec3, f64, u64), String> {
    let r0 = R_EARTH + 120_000.0;
    let gamma = -2.0_f64.to_radians();
    let mut y = vec![
        r0,
        0.0,
        0.0,
        RE_SPEED * gamma.sin(),
        RE_SPEED * gamma.cos(),
        0.0,
    ];
    let mut f = |_t: f64, yy: &[f64]| reentry_rhs(yy);
    let chunk = 0.25_f64;
    let rtol = 1e-11;
    let atol = 1e-9;
    let mut t = 0.0_f64;
    let mut total_steps = 0u64;
    while t < 5000.0 {
        let sol = dopri5_integrate(&mut f, t, t + chunk, &y, rtol, atol, chunk)?;
        total_steps += sol.steps;
        let r_end = Vec3::new(sol.y[0], sol.y[1], sol.y[2]).norm();
        if r_end <= R_EARTH {
            // Bisection inside this chunk for the exact crossing.
            let mut lo = 0.0_f64;
            let mut hi = chunk;
            for _ in 0..48 {
                let mid = 0.5 * (lo + hi);
                let s2 = dopri5_integrate(&mut f, t, t + mid, &y, rtol, atol, mid.max(1e-9))?;
                let r2 = Vec3::new(s2.y[0], s2.y[1], s2.y[2]).norm();
                if r2 <= R_EARTH {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            let s2 = dopri5_integrate(&mut f, t, t + hi, &y, rtol, atol, hi.max(1e-9))?;
            return Ok((
                Vec3::new(s2.y[0], s2.y[1], s2.y[2]),
                t + hi,
                total_steps,
            ));
        }
        y = sol.y;
        t += chunk;
    }
    Err("reference reentry did not reach the surface within 5000 s".to_string())
}

fn range_angle(pos: Vec3) -> f64 {
    // Entry point is on +X; motion is towards +Y. Range angle measured about +Z.
    pos.y.atan2(pos.x).abs()
}

fn bench_reentry() -> BenchResult {
    let start = Instant::now();
    let name = "再入弹道落点偏差";
    let run = || -> Result<BenchResult, String> {
        let sc = reentry_scenario();
        let mut sim = Simulation::new(&sc)?;
        let max_ticks = (4000.0 / sc.dt_core) as u64;
        let mut impact: Option<SimEvent> = None;
        for _ in 0..max_ticks {
            sim.step_one_tick()?;
            if let Some(ev) = sim
                .world
                .events
                .events
                .iter()
                .rev()
                .find(|e| e.kind == kinds::GROUND_IMPACT)
            {
                impact = Some(ev.clone());
                break;
            }
        }
        let ev = impact.ok_or("core reentry did not impact the surface within time limit")?;
        let arr = ev.data["position_body_frame_m"]
            .as_array()
            .ok_or("impact event missing position")?;
        let p_core = Vec3::new(
            arr[0].as_f64().unwrap_or(0.0),
            arr[1].as_f64().unwrap_or(0.0),
            arr[2].as_f64().unwrap_or(0.0),
        );
        let (p_ref, t_ref, ref_steps) = reference_reentry()?;
        let angle_core = range_angle(p_core);
        let angle_ref = range_angle(p_ref);
        let range_core = angle_core * R_EARTH;
        let range_ref = angle_ref * R_EARTH;
        let deviation = (range_core - range_ref).abs();
        let rel = deviation / range_ref;
        let passed = rel.is_finite() && rel < 0.05;
        let core_impact_speed = ev.data["impact_speed_m_s"].as_f64().unwrap_or(0.0);
        Ok(result(
            2,
            "B2",
            name,
            "landing_range_deviation / reference_range",
            rel,
            "ratio",
            0.05,
            "<",
            passed,
            json!({
                "core_range_km": range_core / 1000.0,
                "reference_range_km": range_ref / 1000.0,
                "deviation_km": deviation / 1000.0,
                "core_flight_time_s": ev.tick as f64 * sc.dt_core,
                "reference_flight_time_s": t_ref,
                "core_impact_speed_m_s": core_impact_speed,
                "core_impact_position_m": p_core.to_array(),
                "reference_impact_position_m": p_ref.to_array(),
                "reference_integrator": "DOPRI5 rtol=1e-11 atol=1e-9",
                "reference_steps": ref_steps,
                "dt_core_s": sc.dt_core,
                "ballistic_coefficient_kg_m2": RE_BETA,
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(2, "B2", name, e, start))
}

// ---------------------------------------------------------------------------- B3

fn bench_conservation() -> BenchResult {
    let start = Instant::now();
    let name = "能量/质量守恒";
    let run = || -> Result<BenchResult, String> {
        // --- energy conservation on an elliptic orbit (24 h) ---
        let sc_e = orbit_elliptic_scenario();
        let mut sim_e = Simulation::new(&sc_e)?;
        let (r0, v0) = {
            let e = sim_e.world.state.get(1).ok_or("entity 1 missing")?;
            (e.frame_pos(), e.body.vel)
        };
        let energy = |r: Vec3, v: Vec3| 0.5 * v.norm_sq() - MU_EARTH / r.norm();
        let e0 = energy(r0, v0);
        let ticks_e = (86_400.0 / sc_e.dt_core).round() as u64;
        sim_e.advance(ticks_e)?;
        let e_ent = sim_e.world.state.get(1).ok_or("entity 1 missing")?;
        let e1 = energy(e_ent.frame_pos(), e_ent.body.vel);
        let energy_rel_err = (e1 - e0).abs() / e0.abs();

        // --- mass conservation + rocket equation during a 20 s burn ---
        let sc_m = rocket_burn_scenario();
        let mut sim_m = Simulation::new(&sc_m)?;
        let (m0, v0m) = {
            let e = sim_m.world.state.get(1).ok_or("entity 1 missing")?;
            (e.body.mass, e.body.vel.norm())
        };
        let g0 = 9.80665_f64;
        let f_thrust = 60_000.0_f64;
        let isp = 345.0_f64;
        let burn_time = 20.0_f64;
        let ticks_m = (burn_time / sc_m.dt_core).round() as u64;
        sim_m.advance(ticks_m)?;
        let e_m = sim_m.world.state.get(1).ok_or("entity 1 missing")?;
        let m1 = e_m.body.mass;
        let dv = (e_m.body.vel - Vec3::ZERO).norm() - v0m;
        let mdot = f_thrust / (isp * g0);
        let expected_burn = mdot * burn_time;
        let actual_burn = m0 - m1;
        let mass_rel_err = (actual_burn - expected_burn).abs() / expected_burn;
        let dv_ideal = isp * g0 * (m0 / m1).ln();
        let dv_rel_err = (dv - dv_ideal).abs() / dv_ideal;

        let value = energy_rel_err
            .max(mass_rel_err)
            .max(dv_rel_err);
        let passed = value.is_finite() && value < 1.0e-3;
        Ok(result(
            3,
            "B3",
            name,
            "max(energy_rel_err, mass_rel_err, rocket_eq_dv_rel_err)",
            value,
            "ratio",
            1.0e-3,
            "<",
            passed,
            json!({
                "energy_rel_err": energy_rel_err,
                "energy_initial_j_per_kg": e0,
                "energy_final_j_per_kg": e1,
                "orbit_ticks": ticks_e,
                "mass_rel_err": mass_rel_err,
                "rocket_mass_initial_kg": m0,
                "rocket_mass_final_kg": m1,
                "propellant_burned_kg": actual_burn,
                "propellant_expected_kg": expected_burn,
                "dv_simulated_m_s": dv,
                "dv_rocket_equation_m_s": dv_ideal,
                "dv_rel_err": dv_rel_err,
                "burn_time_s": burn_time,
                "dt_core_mass_s": sc_m.dt_core,
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(3, "B3", name, e, start))
}

// ---------------------------------------------------------------------------- B4

fn bench_frame_switch() -> BenchResult {
    let start = Instant::now();
    let name = "参考系切换连续性";
    let run = || -> Result<BenchResult, String> {
        let sc = earth_moon_switch_scenario();
        let mut sim = Simulation::new(&sc)?;
        let moon_id = sim
            .world
            .frames
            .find_by_name("Moon")
            .ok_or("Moon frame missing")?;
        let mut switch: Option<SimEvent> = None;
        for _ in 0..4000 {
            sim.step_one_tick()?;
            if let Some(ev) = sim
                .world
                .events
                .events
                .iter()
                .find(|e| e.kind == kinds::FRAME_SWITCH)
            {
                switch = Some(ev.clone());
                break;
            }
        }
        let ev = switch.ok_or("no frame switch occurred within the simulated window")?;
        let err_p = ev.data["continuity_error_m"].as_f64().unwrap_or(f64::NAN);
        let err_v = ev.data["continuity_error_m_s"].as_f64().unwrap_or(f64::NAN);
        let to_name = ev.data["to_name"].as_str().unwrap_or("");
        let from_name = ev.data["from_name"].as_str().unwrap_or("");
        let e = sim.world.state.get(1).ok_or("entity 1 missing")?;
        let state_finite = e.frame_pos().is_finite() && e.body.vel.is_finite();
        let on_moon_frame = e.frame == moon_id;
        let thresh = 1.0e-5_f64;
        let passed = to_name == "Moon"
            && on_moon_frame
            && state_finite
            && err_p.is_finite()
            && err_p <= thresh
            && err_v.is_finite()
            && err_v <= 1.0e-9;
        Ok(result(
            4,
            "B4",
            name,
            "max_frame_continuity_error",
            err_p,
            "m",
            thresh,
            "<=",
            passed,
            json!({
                "switch_tick": ev.tick,
                "from_frame": from_name,
                "to_frame": to_name,
                "continuity_error_m": err_p,
                "continuity_error_m_s": err_v,
                "entity_frame_after": e.frame,
                "state_finite": state_finite,
                "threshold_note": "position continuity <= 1e-5 m and velocity continuity <= 1e-9 m/s (draft); no jump allowed",
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(4, "B4", name, e, start))
}

// ---------------------------------------------------------------------------- B5

fn bench_speed_limit() -> BenchResult {
    let start = Instant::now();
    let name = "相对论速度上限 v < c";
    let run = || -> Result<BenchResult, String> {
        let sc = speed_limit_scenario();
        let mut sim = Simulation::new(&sc)?;
        // (a) direct state modification beyond c
        sim.execute(
            "human:bench",
            Command::SetState {
                entity: 1,
                pos: None,
                vel: Some(Vec3::new(0.0, 1.5 * C, 0.0)),
                mass: None,
                attitude: None,
                ang_vel: None,
            },
        )?;
        let before = sim.world.state.get(1).ok_or("entity 1 missing")?.body.vel.norm();
        sim.step_one_tick()?;
        let after_set = sim.world.state.get(1).ok_or("entity 1 missing")?.body.vel.norm();

        // (b) continuous thrust trying to push past c
        let mut max_ratio = after_set / C;
        let mut reached_clamp_region = false;
        for _ in 0..400 {
            sim.step_one_tick()?;
            let speed = sim.world.state.get(1).ok_or("entity 1 missing")?.body.vel.norm();
            let ratio = speed / C;
            if ratio >= 0.999 {
                reached_clamp_region = true;
            }
            if ratio > max_ratio {
                max_ratio = ratio;
            }
        }
        let final_speed = sim.world.state.get(1).ok_or("entity 1 missing")?.body.vel.norm();
        let clamp_events = sim
            .world
            .events
            .query(None, None, Some(kinds::SPEED_CLAMPED), None)
            .len();
        let passed = before > C
            && after_set < C
            && final_speed < C
            && max_ratio < 1.0
            && reached_clamp_region
            && clamp_events >= 2;
        Ok(result(
            5,
            "B5",
            name,
            "max_observed_speed / c",
            max_ratio,
            "ratio",
            1.0,
            "<",
            passed,
            json!({
                "speed_before_clamp_over_c": before / C,
                "speed_after_first_clamp_over_c": after_set / C,
                "final_speed_over_c": final_speed / C,
                "c_limit_target_over_c": C_LIMIT / C,
                "max_observed_over_c": max_ratio,
                "speed_clamped_events": clamp_events,
                "reached_clamp_region": reached_clamp_region,
                "note": "v < c hard clamp applies in both single-player and multiplayer modes",
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(5, "B5", name, e, start))
}

// ---------------------------------------------------------------------------- B6

fn bench_fixed_step() -> BenchResult {
    let start = Instant::now();
    let name = "固定步长（加速下步长序列不变、不丢步）";
    let run = || -> Result<BenchResult, String> {
        let ticks = 2000u64;
        // Run A: plain run at 1x, no budget throttling.
        let sc_a = fixed_step_scenario();
        let mut a = Simulation::new(&sc_a)?;
        a.advance(ticks)?;

        // Run B: 1000x requested wall-clock acceleration + aggressive tick budget throttling.
        let mut sc_b = fixed_step_scenario();
        sc_b.name = "fixed_step_accelerated".to_string();
        sc_b.initial_time_scale = 1000.0;
        sc_b.min_time_scale = Some(1.0e-3);
        sc_b.per_tick_budget_us = Some(1.0e-6);
        let mut b = Simulation::new(&sc_b)?;
        b.execute("ai:bench", Command::SetTimeScale { scale: 1000.0 })?;
        b.execute("ai:bench", Command::Step { ticks })?;

        let mut mismatches: Vec<String> = Vec::new();
        if a.world.tick != ticks || b.world.tick != ticks {
            mismatches.push("tick count differs".to_string());
        }
        if a.scheduler.executed_ticks != ticks || b.scheduler.executed_ticks != ticks {
            mismatches.push("executed_ticks differs".to_string());
        }
        if a.scheduler.dropped_ticks != 0 || b.scheduler.dropped_ticks != 0 {
            mismatches.push("dropped_ticks != 0".to_string());
        }
        if a.scheduler.step_digest != b.scheduler.step_digest {
            mismatches.push("step_digest differs".to_string());
        }
        if a.scheduler.domain_steps != b.scheduler.domain_steps {
            mismatches.push("domain step counts differ".to_string());
        }
        if a.state_hash() != b.state_hash() {
            mismatches.push("state hash differs".to_string());
        }
        let b_throttled = b.scheduler.time_scale < 1000.0 && b.scheduler.budget_overruns > 0;
        if !b_throttled {
            mismatches.push("run B was not throttled by wall-clock budget".to_string());
        }
        let passed = mismatches.is_empty();
        Ok(result(
            6,
            "B6",
            name,
            "step_sequence_mismatch_count",
            mismatches.len() as f64,
            "count",
            0.0,
            "==",
            passed,
            json!({
                "ticks": ticks,
                "a_executed_ticks": a.scheduler.executed_ticks,
                "b_executed_ticks": b.scheduler.executed_ticks,
                "a_dropped_ticks": a.scheduler.dropped_ticks,
                "b_dropped_ticks": b.scheduler.dropped_ticks,
                "a_step_digest": format!("{:016x}", a.scheduler.step_digest),
                "b_step_digest": format!("{:016x}", b.scheduler.step_digest),
                "a_domain_steps": a.scheduler.domain_steps,
                "b_domain_steps": b.scheduler.domain_steps,
                "a_state_hash": format!("{:016x}", a.state_hash()),
                "b_state_hash": format!("{:016x}", b.state_hash()),
                "a_time_scale": a.scheduler.time_scale,
                "b_requested_time_scale": b.scheduler.requested_scale,
                "b_effective_time_scale": b.scheduler.time_scale,
                "b_budget_overruns": b.scheduler.budget_overruns,
                "mismatches": mismatches,
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(6, "B6", name, e, start))
}

// ---------------------------------------------------------------------------- B7

fn bench_replay_determinism() -> BenchResult {
    let start = Instant::now();
    let name = "回放确定性（哈希一致）";
    let run = || -> Result<BenchResult, String> {
        let sc = fixed_step_scenario();
        let mut sim = Simulation::new(&sc)?;
        sim.execute(
            "human:bench",
            Command::RecordStart {
                label: Some("b7_replay".to_string()),
                checkpoint_interval: Some(1),
            },
        )?;
        let script: Vec<(u64, Command)> = vec![
            (
                100,
                Command::SendInput {
                    entity: 1,
                    throttle: Some(0.0),
                    pitch: None,
                    yaw: None,
                    roll: None,
                },
            ),
            (
                140,
                Command::SendInput {
                    entity: 1,
                    throttle: Some(1.0),
                    pitch: Some(0.1),
                    yaw: Some(0.0),
                    roll: None,
                },
            ),
            (
                300,
                Command::ScheduleEvent {
                    tick: 500,
                    kind: "ScriptedMarker".to_string(),
                    message: "scripted event at tick 500".to_string(),
                    data: json!({"marker": 42}),
                },
            ),
            (
                1200,
                Command::SendInput {
                    entity: 1,
                    throttle: Some(0.0),
                    pitch: None,
                    yaw: None,
                    roll: None,
                },
            ),
        ];
        let total_ticks = 5000u64;
        let mut idx = 0usize;
        while sim.world.tick < total_ticks {
            let t = sim.world.tick;
            while idx < script.len() && script[idx].0 == t {
                let cmd = script[idx].1.clone();
                sim.execute("ai:bench", cmd)?;
                idx += 1;
            }
            sim.step_one_tick()?;
        }
        sim.execute("ai:bench", Command::RecordStop)?;
        let rec = sim.last_recording.clone().ok_or("no recording produced")?;
        let rep1 = replay_recording(&rec)?;
        let rep2 = replay_recording(&rec)?;
        let mut failures: Vec<String> = Vec::new();
        if !rep1.ok {
            failures.push(format!("replay 1 mismatched at {} checkpoint(s)", rep1.mismatches.len()));
        }
        if !rep2.ok {
            failures.push(format!("replay 2 mismatched at {} checkpoint(s)", rep2.mismatches.len()));
        }
        if rep1.final_state_hash != rec.final_hash || rep1.final_events_hash != rec.final_events_hash {
            failures.push("replay final hash differs from recording".to_string());
        }
        if rep2.final_state_hash != rep1.final_state_hash || rep2.final_events_hash != rep1.final_events_hash {
            failures.push("repeated replays differ".to_string());
        }
        let recorded_events = sim.world.events.query(None, None, Some("ScriptedMarker"), None).len();
        if recorded_events != 1 {
            failures.push(format!("expected 1 ScriptedMarker event, got {recorded_events}"));
        }
        let mismatch_count = rep1.mismatches.len() + rep2.mismatches.len() + failures.len();
        let passed = failures.is_empty() && rep1.ok && rep2.ok;
        Ok(result(
            7,
            "B7",
            name,
            "replay_mismatch_count",
            mismatch_count as f64,
            "count",
            0.0,
            "==",
            passed,
            json!({
                "total_ticks": total_ticks,
                "recorded_commands": rec.commands.len(),
                "checkpoints": rec.checkpoints.len(),
                "replay1": {
                    "ok": rep1.ok,
                    "checkpoints_compared": rep1.checkpoints_compared,
                    "commands_applied": rep1.commands_applied,
                    "final_state_hash": format!("{:016x}", rep1.final_state_hash),
                    "final_events_hash": format!("{:016x}", rep1.final_events_hash),
                    "mismatches": rep1.mismatches,
                },
                "replay2": {
                    "ok": rep2.ok,
                    "final_state_hash": format!("{:016x}", rep2.final_state_hash),
                    "final_events_hash": format!("{:016x}", rep2.final_events_hash),
                },
                "recording_final_hash": format!("{:016x}", rec.final_hash),
                "recording_final_events_hash": format!("{:016x}", rec.final_events_hash),
                "failures": failures,
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(7, "B7", name, e, start))
}

// ---------------------------------------------------------------------------- B8

#[cfg(windows)]
pub fn peak_working_set_bytes() -> Option<u64> {
    use windows_sys::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS};
    use windows_sys::Win32::System::Threading::GetCurrentProcess;
    unsafe {
        let mut pmc: PROCESS_MEMORY_COUNTERS = std::mem::zeroed();
        pmc.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
        let ok = GetProcessMemoryInfo(GetCurrentProcess(), &mut pmc, pmc.cb);
        if ok != 0 {
            Some(pmc.PeakWorkingSetSize as u64)
        } else {
            None
        }
    }
}

#[cfg(not(windows))]
pub fn peak_working_set_bytes() -> Option<u64> {
    let status = std::fs::read_to_string("/proc/self/status").ok()?;
    for line in status.lines() {
        if let Some(rest) = line.strip_prefix("VmHWM:") {
            let kb: u64 = rest.split_whitespace().next()?.parse().ok()?;
            return Some(kb * 1024);
        }
    }
    None
}

fn bench_memory_budget() -> BenchResult {
    let start = Instant::now();
    let name = "4GB 内存预算";
    let run = || -> Result<BenchResult, String> {
        let n_entities = 1000usize;
        let sc = memory_budget_scenario(n_entities);
        let mut sim = Simulation::new(&sc)?;
        sim.execute(
            "human:bench",
            Command::RecordStart {
                label: Some("b8_memory".to_string()),
                checkpoint_interval: Some(100),
            },
        )?;
        let ticks = 1000u64;
        for _ in 0..ticks {
            sim.step_one_tick()?;
        }
        sim.execute("human:bench", Command::RecordStop)?;
        let entity_count = sim.world.state.len();
        let part_count: usize = sim
            .world
            .state
            .entities
            .values()
            .map(|e| e.assembly.as_ref().map(|a| a.parts.len()).unwrap_or(0))
            .sum();
        let history_frames = sim.history.len();
        let checkpoints = sim
            .last_recording
            .as_ref()
            .map(|r| r.checkpoints.len())
            .unwrap_or(0);
        let peak_bytes = peak_working_set_bytes();
        let peak_mib = peak_bytes.map(|b| b as f64 / (1024.0 * 1024.0));
        let limit_mib = 4096.0_f64;
        let value = peak_mib.unwrap_or(f64::NAN);
        let passed = peak_mib.map(|m| m <= limit_mib).unwrap_or(false)
            && entity_count == n_entities
            && part_count == n_entities * 3
            && history_frames > 0
            && checkpoints > 0;
        Ok(result(
            8,
            "B8",
            name,
            "peak_working_set",
            value,
            "MiB",
            limit_mib,
            "<=",
            passed,
            json!({
                "entities": entity_count,
                "assembled_parts": part_count,
                "ticks": ticks,
                "dt_core_s": sc.dt_core,
                "history_retained_frames": history_frames,
                "history_max_frames": sc.history.max_frames,
                "recording_checkpoints": checkpoints,
                "peak_working_set_mib": peak_mib,
                "peak_working_set_measurement": if cfg!(windows) { "GetProcessMemoryInfo.PeakWorkingSetSize" } else { "VmHWM" },
                "wall_seconds": start.elapsed().as_secs_f64(),
            }),
            start.elapsed().as_secs_f64() * 1000.0,
        ))
    };
    run().unwrap_or_else(|e| err_bench(8, "B8", name, e, start))
}

// ---------------------------------------------------------------------------- driver

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct VerificationReport {
    pub report_version: String,
    pub engine_version: String,
    pub platform: String,
    pub generated_unix_s: u64,
    pub generated_utc: String,
    pub draft_thresholds: bool,
    pub passed_all: bool,
    pub passed_count: usize,
    pub total_count: usize,
    pub results: Vec<BenchResult>,
    pub notes: Vec<String>,
}

pub fn run_all_benchmarks() -> Vec<BenchResult> {
    vec![
        bench_orbit_24h(),
        bench_reentry(),
        bench_conservation(),
        bench_frame_switch(),
        bench_speed_limit(),
        bench_fixed_step(),
        bench_replay_determinism(),
        bench_memory_budget(),
    ]
}

pub fn run_all() -> VerificationReport {
    let results = run_all_benchmarks();
    let passed_count = results.iter().filter(|r| r.passed).count();
    let total_count = results.len();
    let generated_unix_s = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    VerificationReport {
        report_version: "PCWVerificationReport/1".to_string(),
        engine_version: pcw_core::CORE_VERSION.to_string(),
        platform: format!("{}/{}", std::env::consts::OS, std::env::consts::ARCH),
        generated_unix_s,
        generated_utc: format_unix_utc(generated_unix_s),
        draft_thresholds: true,
        passed_all: passed_count == total_count,
        passed_count,
        total_count,
        results,
        notes: vec![
            "Thresholds are draft values from 10_Verification.md and require human sign-off.".to_string(),
            "Standard library only (Rust); deterministic single-threaded fixed-order reduction.".to_string(),
            "B8 peak working set measured for the whole verification process on this machine.".to_string(),
        ],
    }
}

/// Format Unix seconds as "YYYY-MM-DD HH:MM:SS UTC" without external crates.
pub fn format_unix_utc(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let (h, m, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    // Howard Hinnant's civil_from_days algorithm.
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if month <= 2 { y + 1 } else { y };
    format!("{year:04}-{month:02}-{d:02} {h:02}:{m:02}:{s:02} UTC")
}