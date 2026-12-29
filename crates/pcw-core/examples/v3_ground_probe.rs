//! v3 ground-collision + gimbal probe: runs real simulations for the 7 ground acceptance
//! scenarios and prints a JSON report to stdout (used to produce reports/core/ground_collision.md).

use pcw_core::command::{Command, Query};
use pcw_core::math::{Quat, Vec3};
use pcw_core::scenario::Scenario;
use pcw_core::Simulation;
use serde_json::{json, Value};

const BASE: &str = include_str!("../../../scenarios/new_benchmark.scenario.json");

fn base() -> Value {
    serde_json::from_str(BASE).unwrap()
}

fn build(mut sc: Value) -> Simulation {
    // ensure rigid body model is enabled
    sc["domains"]["ground"]["collision_model"] = json!("rigid_body");
    let scenario: Scenario = serde_json::from_value(sc).unwrap();
    Simulation::new(&scenario).unwrap()
}

fn entity_pos(sc: &mut Value, x: f64, y: f64, z: f64) {
    sc["entities"][0]["pos"] = json!({"x": x, "y": y, "z": z});
}
fn entity_vel(sc: &mut Value, x: f64, y: f64, z: f64) {
    sc["entities"][0]["vel"] = json!({"x": x, "y": y, "z": z});
}
fn q_array(q: Quat) -> Value {
    json!([q.w, q.x, q.y, q.z])
}
fn entity_att(sc: &mut Value, q: Quat) {
    sc["entities"][0]["attitude"] = json!({"w": q.w, "x": q.x, "y": q.y, "z": q.z});
}
fn contact_radius(sc: &Value) -> f64 {
    sc["entities"][0]["tags"]["contact_radius"]
        .as_str()
        .unwrap()
        .parse::<f64>()
        .unwrap()
}
fn launch_quat() -> Quat {
    Quat { w: 0.7071067811865476, x: 0.0, y: -0.7071067811865476, z: 0.0 }
}
const R_EARTH: f64 = 6_371_000.0;

fn step(sim: &mut Simulation, ticks: u64) {
    sim.execute("probe", Command::Step { ticks }).unwrap();
}
fn derived(sim: &mut Simulation, e: u32) -> Value {
    sim.query("probe", Query::Derived { entity: e }).unwrap()
}
fn events(sim: &mut Simulation) -> Vec<Value> {
    sim.query(
        "probe",
        Query::Events { from_tick: None, to_tick: None, kind: None, entity: None },
    )
    .unwrap()["events"]
        .as_array()
        .cloned()
        .unwrap_or_default()
}
fn kinds(evs: &[Value]) -> Vec<Value> {
    evs.iter().map(|e| e["kind"].clone()).collect()
}
fn find_events<'a>(evs: &'a [Value], kind: &str) -> Vec<&'a Value> {
    evs.iter().filter(|e| e["kind"] == kind).collect()
}

fn scenario1_pad_rest_and_launch() -> Value {
    let sc = base();
    let mut sim = build(sc);
    step(&mut sim, 40); // 2 s at dt=0.05
    let ev_pre = events(&mut sim);
    let pre = derived(&mut sim, 1);
    // ignite stage 0 + full throttle
    sim.execute("probe", Command::ActivateNextStage { entity: 1 }).unwrap();
    sim.execute(
        "probe",
        Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None },
    )
    .unwrap();
    step(&mut sim, 80); // 4 s
    let ev_post = events(&mut sim);
    let post = derived(&mut sim, 1);
    let ground_pre: Vec<Value> = ev_pre
        .iter()
        .filter(|e| {
            let k = e["kind"].as_str().unwrap_or("");
            k == "GroundContact" || k == "GroundImpact" || k == "Landed" || k == "Liftoff"
        })
        .cloned()
        .collect();
    let ground_post: Vec<Value> = ev_post
        .iter()
        .filter(|e| {
            let k = e["kind"].as_str().unwrap_or("");
            k == "GroundContact" || k == "GroundImpact" || k == "Landed" || k == "Liftoff"
        })
        .cloned()
        .collect();
    json!({
        "scenario": "1_pad_rest_2s_then_ignition",
        "pre_ticks": 40,
        "pre_events_ground": ground_pre,
        "pre_landed": pre["landed"],
        "pre_launch_clamp": pre["launch_clamp"],
        "pre_ground_contact": pre["ground_contact"],
        "pre_clearance_m": pre["clearance_m"],
        "pre_speed_m_s": pre["speed_m_s"],
        "post_ground_events": ground_post,
        "post_altitude_m": post["altitude_m"],
        "post_vertical_speed_m_s": post["vertical_speed_m_s"],
        "post_landed": post["landed"],
        "post_launch_clamp": post["launch_clamp"],
        "post_ground_contact": post["ground_contact"],
        "liftoff_count": find_events(&ev_post, "Liftoff").len(),
    })
}

fn scenario2_light_landing() -> Value {
    let mut sc = base();
    let cr = contact_radius(&sc);
    entity_pos(&mut sc, R_EARTH + cr + 0.04, 0.0, 0.0);
    entity_vel(&mut sc, 0.0, 0.0, 0.0);
    let mut sim = build(sc);
    let mut min_clearance = f64::INFINITY;
    let mut max_clearance_after_contact: f64 = 0.0;
    let mut first_contact_tick: Option<u64> = None;
    let mut max_speed_after: f64 = 0.0;
    let mut min_speed_after: f64 = f64::INFINITY;
    let mut track = Vec::new();
    for tick in 1..=300u64 {
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        let clr = d["ground_clearance_m"].as_f64().unwrap_or(0.0);
        let spd = d["speed_m_s"].as_f64().unwrap_or(0.0);
        min_clearance = min_clearance.min(clr);
        if d["ground_contact"].as_bool().unwrap_or(false) && first_contact_tick.is_none() {
            first_contact_tick = Some(tick);
        }
        if first_contact_tick.is_some() {
            max_clearance_after_contact = max_clearance_after_contact.max(clr);
            max_speed_after = max_speed_after.max(spd);
            min_speed_after = min_speed_after.min(spd);
        }
        if tick <= 80 || tick % 40 == 0 {
            track.push(json!({
                "tick": tick,
                "t": tick as f64 * 0.05,
                "clearance_m": clr,
                "speed_m_s": spd,
                "landed": d["landed"],
                "ground_contact": d["ground_contact"],
            }));
        }
    }
    let evs = events(&mut sim);
    let d = derived(&mut sim, 1);
    json!({
        "scenario": "2_light_landing_0p9ms_upright",
        "spawn_clearance_m": 0.04,
        "first_contact_tick": first_contact_tick,
        "ground_contact_events": find_events(&evs, "GroundContact"),
        "ground_impact_event_count": find_events(&evs, "GroundImpact").len(),
        "landed_events": find_events(&evs, "Landed"),
        "liftoff_events": find_events(&evs, "Liftoff").len(),
        "structure_events": find_events(&evs, "StructuralBreakup").len(),
        "min_clearance_m": min_clearance,
        "max_clearance_after_first_contact_m": max_clearance_after_contact,
        "min_speed_after_contact": min_speed_after,
        "max_speed_after_contact": max_speed_after,
        "final_landed": d["landed"],
        "final_crashed": d["crashed"],
        "final_clearance_m": d["clearance_m"],
        "final_ground_clearance_m": d["ground_clearance_m"],
        "final_speed_m_s": d["speed_m_s"],
        "final_tilt_hint": "upright",
        "track": track,
    })
}

fn scenario3_tilted_drop() -> Value {
    let mut sc = base();
    let cr = contact_radius(&sc);
    let tilt_deg = 20.0_f64;
    let q_tilt = Quat::from_axis_angle(Vec3::Z, tilt_deg.to_radians());
    let q = q_tilt.mul(launch_quat()).normalize();
    entity_att(&mut sc, q);
    // generous starting height so the tilted geometry clearly clears the pad (no initial clamp)
    entity_pos(&mut sc, R_EARTH + cr + 0.25, 0.0, 0.0);
    entity_vel(&mut sc, 0.0, 0.0, 0.0);
    let mut sim = build(sc);
    let mut max_ang = 0.0_f64;
    let mut min_clearance = f64::INFINITY;
    let mut min_speed_after = f64::INFINITY;
    let mut max_speed_after = 0.0_f64;
    let mut track = Vec::new();
    for tick in 1..=400u64 {
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        let clr = d["ground_clearance_m"].as_f64().unwrap_or(0.0);
        let spd = d["speed_m_s"].as_f64().unwrap_or(0.0);
        let ang = d["velocity_frame_m_s"].as_array().map(|a| {
            a.iter().filter_map(|v| v.as_f64()).map(|v| v * v).sum::<f64>().sqrt()
        }).unwrap_or(0.0);
        min_clearance = min_clearance.min(clr);
        // frame angular velocity via attitude? use derived angular? not present; track position speed
        let _ = ang;
        if tick % 20 == 0 || (d["landed"].as_bool().unwrap_or(false) && tick % 10 == 0) {
            track.push(json!({"tick": tick, "t": tick as f64*0.05, "clearance_m": clr, "speed_m_s": spd, "landed": d["landed"], "ground_contact": d["ground_contact"]}));
        }
        if tick > 20 && d["ground_contact"].as_bool().unwrap_or(false) {
            min_speed_after = min_speed_after.min(spd);
            max_speed_after = max_speed_after.max(spd);
        }
        max_ang = max_ang.max(spd);
    }
    let evs = events(&mut sim);
    let d = derived(&mut sim, 1);
    json!({
        "scenario": "3_tilted_20deg_low_drop",
        "initial_tilt_deg": tilt_deg,
        "spawn_clearance_above_upright_contact_m": 0.25,
        "ground_contact_events": find_events(&evs, "GroundContact"),
        "ground_impact_event_count": find_events(&evs, "GroundImpact").len(),
        "landed_events": find_events(&evs, "Landed"),
        "liftoff_events": find_events(&evs, "Liftoff").len(),
        "structure_events": find_events(&evs, "StructuralBreakup").len(),
        "min_clearance_m": min_clearance,
        "final_landed": d["landed"],
        "final_crashed": d["crashed"],
        "final_clearance_m": d["clearance_m"],
        "final_ground_clearance_m": d["ground_clearance_m"],
        "final_speed_m_s": d["speed_m_s"],
        "max_speed_seen": max_ang,
        "min_speed_after_contact": min_speed_after,
        "max_speed_after_contact": max_speed_after,
        "track": track,
    })
}

fn scenario4_horizontal_slide() -> Value {
    let mut sc = base();
    let _cr = contact_radius(&sc);
    let tilt_deg = 90.0_f64;
    let q_tilt = Quat::from_axis_angle(Vec3::Z, tilt_deg.to_radians());
    let q = q_tilt.mul(launch_quat()).normalize();
    entity_att(&mut sc, q);
    // lying on its side: radial half-width ~ 1.0 m; tangential velocity 12 m/s along +Y.
    entity_pos(&mut sc, R_EARTH + 1.0 + 0.05, 0.0, 0.0);
    entity_vel(&mut sc, 0.0, 12.0, 0.0);
    let mut sim = build(sc);
    let mut track = Vec::new();
    let mut v0_h = 0.0_f64;
    for tick in 1..=500u64 {
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        let v = d["velocity_frame_m_s"].as_array().cloned().unwrap_or_default();
        let vy = v.get(1).and_then(|x| x.as_f64()).unwrap_or(0.0);
        let vx = v.first().and_then(|x| x.as_f64()).unwrap_or(0.0);
        let vz = v.get(2).and_then(|x| x.as_f64()).unwrap_or(0.0);
        let vh = (vx * vx + vy * vy + vz * vz).sqrt();
        if tick == 1 {
            v0_h = vh;
        }
        if tick % 20 == 0 || tick <= 5 {
            track.push(json!({"tick": tick, "t": tick as f64*0.05, "speed_m_s": d["speed_m_s"], "speed_m_s_norm": vh, "vx": vx, "vy": vy, "vz": vz, "landed": d["landed"], "ground_contact": d["ground_contact"]}));
        }
    }
    let evs = events(&mut sim);
    let d = derived(&mut sim, 1);
    let v = d["velocity_frame_m_s"].as_array().cloned().unwrap_or_default();
    let vy = v.get(1).and_then(|x| x.as_f64()).unwrap_or(0.0);
    let vx = v.first().and_then(|x| x.as_f64()).unwrap_or(0.0);
    let vz = v.get(2).and_then(|x| x.as_f64()).unwrap_or(0.0);
    let vh = (vx * vx + vy * vy + vz * vz).sqrt();
    json!({
        "scenario": "4_horizontal_slide_lying_12ms",
        "initial_tangential_speed_m_s": 12.0,
        "speed_at_tick1_m_s": v0_h,
        "final_horizontal_speed_m_s": vh,
        "final_vy_m_s": vy,
        "ground_contact_events": find_events(&evs, "GroundContact").len(),
        "ground_impact_events": find_events(&evs, "GroundImpact").len(),
        "landed_events": find_events(&evs, "Landed"),
        "structure_events": find_events(&evs, "StructuralBreakup").len(),
        "final_landed": d["landed"],
        "final_crashed": d["crashed"],
        "final_clearance_m": d["clearance_m"],
        "final_ground_clearance_m": d["ground_clearance_m"],
        "track": track,
    })
}

fn scenario5_high_speed(target_speed: f64, ticks: u64) -> Value {
    let mut sc = base();
    let cr = contact_radius(&sc);
    let g = 9.8_f64;
    let h = target_speed * target_speed / (2.0 * g);
    entity_pos(&mut sc, R_EARTH + cr + h, 0.0, 0.0);
    entity_vel(&mut sc, 0.0, 0.0, 0.0);
    let mut sim = build(sc);
    step(&mut sim, ticks);
    let evs = events(&mut sim);
    let d = derived(&mut sim, 1);
    let gc = find_events(&evs, "GroundContact");
    let gi = find_events(&evs, "GroundImpact");
    let sb = find_events(&evs, "StructuralBreakup");
    let cs = find_events(&evs, "ComponentSeparated");
    let landed = find_events(&evs, "Landed");
    // Check every derived entity referenced by separated ids / all live entities via trying ids.
    let mut entity_checks = Vec::new();
    for eid in 1..=12u32 {
        if let Ok(dd) = sim.query("probe", Query::Derived { entity: eid }) {
            let finite = dd.get("position_frame_m").is_some() && dd["speed_m_s"].as_f64().map(|v| v.is_finite()).unwrap_or(false)
                && dd["mass_kg"].as_f64().map(|v| v.is_finite() && v > 0.0).unwrap_or(false);
            entity_checks.push(json!({
                "entity": eid,
                "name": dd["name"],
                "kind_landed": dd["landed"],
                "crashed": dd["crashed"],
                "structure_failed": dd["structure_failed"],
                "altitude_m": dd["altitude_m"],
                "speed_m_s": dd["speed_m_s"],
                "clearance_m": dd["clearance_m"],
                "ground_clearance_m": dd["ground_clearance_m"],
                "finite": finite,
            }));
        }
    }
    json!({
        "scenario": format!("5_high_speed_impact_{target_speed}ms"),
        "target_impact_speed_m_s": target_speed,
        "drop_height_m": h,
        "ground_contact_events": gc,
        "ground_impact_events": gi,
        "structural_breakup_count": sb.len(),
        "structural_breakup_events": sb,
        "component_separated_count": cs.len(),
        "component_separated_events": cs,
        "landed_events": landed,
        "final_entity1": {
            "landed": d["landed"],
            "crashed": d["crashed"],
            "structure_failed": d["structure_failed"],
            "control_authority": d["control_authority"],
            "speed_m_s": d["speed_m_s"],
            "clearance_m": d["clearance_m"],
            "thrust_n": d["thrust_n"],
            "launch_clamp": d["launch_clamp"],
        },
        "entities": entity_checks,
    })
}

fn scenario6_parachute_landing() -> Value {
    let mut sc = base();
    let cr = contact_radius(&sc);
    entity_pos(&mut sc, R_EARTH + cr + 0.20, 0.0, 0.0);
    // gentle descent/tangential drift; chute deploys via stage 1 before contact.
    entity_vel(&mut sc, -0.4, 1.5, 0.0);
    let mut sim = build(sc);
    // stage 0 ignition (throttle stays 0), then stage 1 shutdown+deploy chute
    sim.execute("probe", Command::ActivateNextStage { entity: 1 }).unwrap();
    sim.execute("probe", Command::ActivateNextStage { entity: 1 }).unwrap();
    let mut track = Vec::new();
    let mut max_upward_speed_after_landed = 0.0_f64;
    let mut landed_tick: Option<u64> = None;
    let mut max_clearance_after_landed = 0.0_f64;
    let mut loaded_before_contact = 0usize;
    let mut loaded_after_contact = 0usize;
    for tick in 1..=300u64 {
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        let vs = d["vertical_speed_m_s"].as_f64().unwrap_or(0.0);
        if d["landed"].as_bool().unwrap_or(false) && landed_tick.is_none() {
            landed_tick = Some(tick);
        }
        let chute_loaded = d["parachutes"]
            .as_array()
            .and_then(|a| a.first())
            .and_then(|p| p["loaded"].as_bool())
            .unwrap_or(false);
        if d["ground_contact"].as_bool().unwrap_or(false) {
            if chute_loaded { loaded_after_contact += 1; }
        } else if chute_loaded {
            loaded_before_contact += 1;
        }
        if let Some(lt) = landed_tick {
            if tick > lt {
                max_upward_speed_after_landed = max_upward_speed_after_landed.max(vs.max(0.0));
                max_clearance_after_landed =
                    max_clearance_after_landed.max(d["ground_clearance_m"].as_f64().unwrap_or(0.0));
            }
        }
        if tick <= 20 || tick % 20 == 0 {
            track.push(json!({
                "tick": tick, "t": tick as f64*0.05,
                "clearance_m": d["ground_clearance_m"],
                "vertical_speed_m_s": vs,
                "speed_m_s": d["speed_m_s"],
                "landed": d["landed"],
                "parachutes": d["parachutes"],
            }));
        }
    }
    let evs = events(&mut sim);
    let d = derived(&mut sim, 1);
    json!({
        "scenario": "6_parachute_soft_touchdown_unload",
        "spawn_clearance_m": 0.20,
        "initial_vel_m_s": [-0.4, 1.5, 0.0],
        "loaded_ticks_before_contact": loaded_before_contact,
        "loaded_ticks_while_in_contact": loaded_after_contact,
        "landed_tick": landed_tick,
        "ground_contact_events": find_events(&evs, "GroundContact").len(),
        "ground_impact_events": find_events(&evs, "GroundImpact"),
        "landed_events": find_events(&evs, "Landed"),
        "structure_events": find_events(&evs, "StructuralBreakup").len(),
        "max_upward_vertical_speed_after_landed_m_s": max_upward_speed_after_landed,
        "max_clearance_after_landed_m": max_clearance_after_landed,
        "final_landed": d["landed"],
        "final_parachutes": d["parachutes"],
        "final_speed_m_s": d["speed_m_s"],
        "final_vertical_speed_m_s": d["vertical_speed_m_s"],
        "final_clearance_m": d["clearance_m"],
        "final_ground_clearance_m": d["ground_clearance_m"],
        "track": track,
    })
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let which = args.first().map(|s| s.as_str()).unwrap_or("all");
    let mut out = serde_json::Map::new();
    if which == "all" || which == "1" {
        out.insert("scenario1".into(), scenario1_pad_rest_and_launch());
    }
    if which == "all" || which == "2" {
        out.insert("scenario2".into(), scenario2_light_landing());
    }
    if which == "all" || which == "3" {
        out.insert("scenario3".into(), scenario3_tilted_drop());
    }
    if which == "all" || which == "4" {
        out.insert("scenario4".into(), scenario4_horizontal_slide());
    }
    if which == "all" || which == "5" {
        out.insert("scenario5_15".into(), scenario5_high_speed(15.0, 500));
        out.insert("scenario5_30".into(), scenario5_high_speed(30.0, 500));
        out.insert("scenario5_60".into(), scenario5_high_speed(60.0, 500));
    }
    if which == "all" || which == "6" {
        out.insert("scenario6".into(), scenario6_parachute_landing());
    }
    println!("{}", serde_json::to_string_pretty(&Value::Object(out)).unwrap());
}
