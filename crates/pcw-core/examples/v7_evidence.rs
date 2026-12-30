//! Real-core v7 evidence generator (no mocks, public core API only).
//! Run from repo root: `cargo run -p pcw-core --example v7_evidence`
//! Writes JSON/txt artifacts into `reports/structural_v7/`.

use pcw_core::command::{Command, Query};
use pcw_core::craft_edit::CraftEditor;
use pcw_core::math::{Quat, Vec3};
use pcw_core::scenario::Scenario;
use pcw_core::{v4, Simulation};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::time::Instant;

const R_EARTH: f64 = 6_371_000.0;

fn out_dir() -> PathBuf {
    let p = PathBuf::from("reports/structural_v7");
    std::fs::create_dir_all(&p).unwrap();
    p
}
fn write_json(name: &str, v: &Value) {
    let p = out_dir().join(name);
    std::fs::write(&p, serde_json::to_string_pretty(v).unwrap() + "\n").unwrap();
    println!("wrote {}", p.display());
}
fn cs(ed: &mut CraftEditor, req: Value) -> Value {
    ed.handle_request(req)
}
fn step(sim: &mut Simulation, ticks: u64) {
    sim.execute("core-evidence", Command::Step { ticks }).unwrap();
}
fn derived(sim: &mut Simulation, e: u32) -> Value {
    sim.query("core-evidence", Query::Derived { entity: e }).unwrap()
}
fn events(sim: &mut Simulation) -> Vec<Value> {
    sim.query("core-evidence", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None })
        .unwrap()["events"]
        .as_array()
        .cloned()
        .unwrap_or_default()
}
fn vec3(v: &Value) -> Vec3 {
    let a = v.as_array().unwrap();
    Vec3::new(a[0].as_f64().unwrap(), a[1].as_f64().unwrap(), a[2].as_f64().unwrap())
}
fn quat(v: &Value) -> Quat {
    let a = v.as_array().unwrap();
    Quat { w: a[0].as_f64().unwrap(), x: a[1].as_f64().unwrap(), y: a[2].as_f64().unwrap(), z: a[3].as_f64().unwrap() }
}
fn pkg_from_craft(craft: Value, tag: &str) -> Value {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "open", "craft": craft}));
    assert_eq!(r["ok"], json!(true), "open craft failed {r}");
    let path = std::env::temp_dir().join(format!("pcw_v7ev_{tag}_{}.pcwcraft.json", std::process::id()));
    let ps = path.to_string_lossy().to_string();
    let r = cs(&mut ed, json!({"id": 2, "op": "save_as", "path": ps}));
    assert_eq!(r["ok"], json!(true), "save failed {r}");
    let pkg: Value = serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
    let _ = std::fs::remove_file(&path);
    pkg
}
fn sim_from_pkg(pkg: Value, mutate: impl FnOnce(&mut Value)) -> Simulation {
    let mut sc = pkg["scenario"].clone();
    sc["domains"]["ground"]["collision_model"] = json!("rigid_body");
    sc["domains"]["atmosphere"]["aero_model"] = json!("legacy");
    mutate(&mut sc);
    let scenario: Scenario = serde_json::from_value(sc).unwrap();
    Simulation::new(&scenario).unwrap()
}
fn rocket_craft() -> Value {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id": 2, "op": "add_part", "def": "tank_steel_kerolox", "attach_to": {"uid": 0, "node": "bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id": 3, "op": "add_part", "def": "engine_kerolox_liquid", "attach_to": {"uid": 1, "node": "bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    r["craft"].clone()
}
fn damage(sim: &mut Simulation, eid: u32, aid: u32, uid: u32, dmg: f64, cause: &str) {
    let body = {
        let cfg = pcw_core::domain::ground::GroundConfig::default();
        sim.world.frames.find_by_name(&cfg.body).and_then(|id| sim.world.frames.get(id).ok().cloned()).unwrap()
    };
    let params = pcw_core::structural::DamageParams::defaults();
    let mut chain = BTreeMap::new();
    let mut q = BTreeMap::new();
    q.insert((eid, aid, uid), dmg);
    pcw_core::structural::apply_damage_queue(&mut sim.world, &mut chain, &body, q, cause, &params);
}
fn total_momentum(d: &Value) -> (Vec3, Vec3) {
    let mut p = Vec3::ZERO;
    let mut l = Vec3::ZERO;
    for a in d["assemblies"].as_array().unwrap() {
        if a["alive"] != json!(true) {
            continue;
        }
        let m = a["mass_kg"].as_f64().unwrap();
        if m <= 1e-9 {
            continue;
        }
        let pos = vec3(&a["position_frame_m"]);
        let vel = vec3(&a["velocity_frame_m_s"]);
        let w_body = vec3(&a["angular_velocity_body_rad_s"]);
        let q_v4 = quat(&a["attitude"]);
        let q_leg = if a["primary"] == json!(true) { q_v4 } else { q_v4.mul(v4::quat_legacy_from_v4().conj()).normalize() };
        let w_world = q_leg.rotate_vec(w_body);
        let im = &a["inertia_local_kg_m2"];
        let mut i = pcw_core::math::Mat3::ZERO;
        for r in 0..3 {
            for c in 0..3 {
                i.m[r][c] = im[r][c].as_f64().unwrap_or(0.0);
            }
        }
        p += vel * m;
        l += pos.cross(vel * m) + i.rotated(q_leg).mul_vec(w_world);
    }
    (p, l)
}
fn exec_brief(sim: &mut Simulation, source: &str, cmd: Command) -> Value {
    match sim.execute(source, cmd) {
        Ok(v) => json!({"ok": true, "result": v}),
        Err(e) => json!({"ok": false, "error": e}),
    }
}
fn derived_brief(d: &Value) -> Value {
    json!({
        "tick": d["tick"],
        "controlled_assembly_id": d["controlled_assembly_id"],
        "control_authority": d["control_authority"],
        "primary_controller_uid": d["primary_controller_uid"],
        "position_frame_m": d["position_frame_m"],
        "velocity_frame_m_s": d["velocity_frame_m_s"],
        "thrust_n": d["thrust_n"],
        "engine_active": d["engine_active"],
        "tags": d["tags"],
        "parts": d["parts"],
        "connections": d["connections"],
        "assemblies": d["assemblies"],
    })
}

fn evidence_structural_breakup() {
    let pkg = pkg_from_craft(rocket_craft(), "breakup");
    let mut sim = sim_from_pkg(pkg, |sc| {
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + 200.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 3.0, "y": 1.5, "z": -1.0});
        sc["entities"][0]["ang_vel"] = json!({"x": 0.05, "y": -0.08, "z": 0.03});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 1);
    let d_before = derived(&mut sim, 1);
    let (p0, l0) = total_momentum(&d_before);
    let hp_tank = d_before["assemblies"][0]["parts"].as_array().unwrap().iter().find(|p| p["uid"] == json!(1)).unwrap()["max_hp"].as_f64().unwrap();
    // partial damage must not split
    damage(&mut sim, 1, 0, 1, hp_tank * 0.5, "evidence_partial");
    let d_partial = derived(&mut sim, 1);
    let partial_assemblies = d_partial["assemblies"].as_array().unwrap().len();
    let partial_conns_alive = d_partial["connections"].as_array().unwrap().iter().all(|c| c["alive"] == json!(true));
    // destroy tank (uid 1) -> Plan A split {ctrl} id0 + {engine} new id
    damage(&mut sim, 1, 0, 1, 1.0e9, "evidence_destroy_tank");
    let evs = events(&mut sim);
    let d = derived(&mut sim, 1);
    let (p1, l1) = total_momentum(&d);
    // kinematic transport field comparison
    let old_pos = vec3(&d_before["position_frame_m"]);
    let old_vel = vec3(&d_before["velocity_frame_m_s"]);
    let w_old = vec3(&d_before["assemblies"][0]["angular_velocity_body_rad_s"]);
    let q_raw = quat(&d["assemblies"][1]["attitude"]);
    let q_old = q_raw.mul(v4::quat_legacy_from_v4().conj()).normalize();
    let w_world = q_old.rotate_vec(w_old);
    let mut transport = Vec::new();
    for a in d["assemblies"].as_array().unwrap() {
        let pos = vec3(&a["position_frame_m"]);
        let vel = vec3(&a["velocity_frame_m_s"]);
        let exp = old_vel + w_world.cross(pos - old_pos);
        transport.push(json!({
            "assembly_id": a["id"], "part_uids": a["part_uids"],
            "com_position_m": a["position_frame_m"], "com_velocity_m_s": a["velocity_frame_m_s"],
            "expected_transport_velocity_m_s": [exp.x, exp.y, exp.z],
            "velocity_error_m_s": (vel - exp).norm(),
            "angular_velocity_body_rad_s": a["angular_velocity_body_rad_s"],
            "inertia_local_kg_m2": a["inertia_local_kg_m2"],
            "reference_area_m2": a["reference_area_m2"],
            "drag_coefficient": a["drag_coefficient"],
            "mass_kg": a["mass_kg"],
        }));
    }
    let old_mass_sum: f64 = d_before["assemblies"][0]["parts"].as_array().unwrap().iter()
        .filter(|p| p["uid"] != json!(1)).map(|p| p["mass_kg"].as_f64().unwrap()).sum();
    let new_mass_sum: f64 = d["assemblies"].as_array().unwrap().iter().map(|a| a["mass_kg"].as_f64().unwrap()).sum();
    let v7_events: Vec<Value> = evs.iter().filter(|e| {
        matches!(e["kind"].as_str(), Some("PartDamaged" | "PartDestroyed" | "Explosion" | "StructuralBreakup" | "ComponentSeparated" | "AssemblyCollision" | "GroundContact"))
    }).cloned().collect();
    write_json("structural_breakup_evidence.json", &json!({
        "label": "real_core_v7: pcw-core Simulation (public API) — Plan A structural breakup",
        "real_core": true,
        "source": "cargo run -p pcw-core --example v7_evidence",
        "case": "rocket(ctrl+tank+engine), tank(uid=1) destroyed by unified apply_damage_queue(cause=evidence_destroy_tank)",
        "partial_damage": {
            "damage_hp": hp_tank * 0.5,
            "assemblies_after_partial": partial_assemblies,
            "all_connections_alive": partial_conns_alive,
            "no_split_on_partial": partial_assemblies == 1 && partial_conns_alive,
        },
        "derived_before": derived_brief(&d_before),
        "derived_after": derived_brief(&d),
        "events_v7": v7_events,
        "event_order": evs.iter().map(|e| json!({"tick": e["tick"], "kind": e["kind"], "message": e["message"]})).collect::<Vec<_>>(),
        "mass_bookkeeping": {
            "surviving_part_mass_before_kg": old_mass_sum,
            "assemblies_mass_after_kg": new_mass_sum,
            "difference_kg": (old_mass_sum - new_mass_sum).abs(),
        },
        "transport_field_check": transport,
        "momentum_before_split": {"linear": [p0.x, p0.y, p0.z], "angular": [l0.x, l0.y, l0.z]},
        "momentum_after_split": {"linear": [p1.x, p1.y, p1.z], "angular": [l1.x, l1.y, l1.z], "note": "destroyed tank mass removed from system, so only surviving assemblies are summed"},
    }));
}

fn evidence_free6dof() {
    let pkg = pkg_from_craft(rocket_craft(), "free6dof");
    let mut sim = sim_from_pkg(pkg, |sc| {
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + 400.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 0.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
        sc["domains"]["propulsion"]["enabled"] = json!(false);
    });
    step(&mut sim, 1);
    let hp = derived(&mut sim, 1)["assemblies"][0]["parts"].as_array().unwrap().iter().find(|p| p["uid"] == json!(1)).unwrap()["max_hp"].as_f64().unwrap();
    damage(&mut sim, 1, 0, 1, hp * 0.5, "evidence_partial");
    let partial_len = derived(&mut sim, 1)["assemblies"].as_array().unwrap().len();
    damage(&mut sim, 1, 0, 1, hp, "evidence_destroy");
    let d_split = derived(&mut sim, 1);
    let aid = d_split["assemblies"].as_array().unwrap()[1]["id"].as_u64().unwrap();
    // 1) drag check at 150 m/s downward
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let f = e.free_assemblies.iter_mut().find(|f| f.id as u64 == aid).unwrap();
        f.velocity_frame_m_s = Vec3::new(-150.0, 0.0, 0.0);
        f.position_frame_m = Vec3::new(R_EARTH + 2000.0, 0.0, 0.0);
        f.on_ground = false;
    }
    let v_before = {
        let e = sim.world.state.get(1).unwrap();
        e.free_assemblies.iter().find(|f| f.id as u64 == aid).unwrap().velocity_frame_m_s
    };
    step(&mut sim, 1);
    let (v_after, g_est) = {
        let e = sim.world.state.get(1).unwrap();
        let f = e.free_assemblies.iter().find(|f| f.id as u64 == aid).unwrap();
        (f.velocity_frame_m_s, sim.world.frames.gravity_two_body(f.frame, f.position_frame_m))
    };
    let dv = v_after - v_before;
    let no_drag = g_est * 0.01;
    // 2) 12 m fall to ground with spin
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let f = e.free_assemblies.iter_mut().find(|f| f.id as u64 == aid).unwrap();
        f.velocity_frame_m_s = Vec3::new(-6.0, 0.0, 0.0);
        f.position_frame_m = Vec3::new(R_EARTH + 12.0, 0.0, 0.0);
        f.ang_vel_body_rad_s = Vec3::new(0.0, 0.6, 0.1);
    }
    let _ = exec_brief(&mut sim, "core-evidence", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None });
    let mut saw_gc = false;
    let mut saw_ac = false;
    let mut min_alt = f64::INFINITY;
    let mut max_speed = 0.0_f64;
    let mut ticks_to_impact = 0u64;
    for i in 0..500u64 {
        step(&mut sim, 1);
        for ev in events(&mut sim) {
            if ev["data"]["assembly_id"] == json!(aid) || ev["data"]["a_assembly_id"] == json!(aid) {
                if ev["kind"] == "GroundContact" { saw_gc = true; }
                if ev["kind"] == "AssemblyCollision" && ev["data"]["b_kind"] == json!("ground") { saw_ac = true; }
            }
        }
        let e = sim.world.state.get(1).unwrap();
        let f = e.free_assemblies.iter().find(|f| f.id as u64 == aid).unwrap();
        min_alt = min_alt.min(f.position_frame_m.norm() - R_EARTH);
        max_speed = max_speed.max(f.velocity_frame_m_s.norm());
        if saw_gc && saw_ac { ticks_to_impact = i + 1; break; }
    }
    let d_end = derived(&mut sim, 1);
    let free_events: Vec<Value> = events(&mut sim).into_iter().filter(|e| {
        e["data"]["assembly_id"] == json!(aid) || e["data"]["a_assembly_id"] == json!(aid)
    }).collect();
    let fa = d_end["assemblies"].as_array().unwrap().iter().find(|a| a["id"] == json!(aid)).cloned().unwrap_or(Value::Null);
    write_json("free_assembly_6dof_evidence.json", &json!({
        "label": "real_core_v7: free assembly 6-DOF (gravity + drag + quaternion + multi-point ground contact)",
        "real_core": true,
        "partial_damage_no_split": partial_len == 1,
        "after_split_assemblies": d_split["assemblies"].as_array().unwrap().len(),
        "free_assembly_id": aid,
        "drag_check_150ms_down": {
            "velocity_before_m_s": [v_before.x, v_before.y, v_before.z],
            "velocity_after_m_s": [v_after.x, v_after.y, v_after.z],
            "dv": [dv.x, dv.y, dv.z],
            "gravity_times_dt_no_drag": [no_drag.x, no_drag.y, no_drag.z],
            "drag_term_m_s": [dv.x - no_drag.x, dv.y - no_drag.y, dv.z - no_drag.z],
            "drag_reduces_downward_accel": dv.x > no_drag.x + 1e-4 && dv.x < no_drag.x + 5.0,
        },
        "drop_12m": {
            "saw_ground_contact": saw_gc,
            "saw_assembly_collision_ground": saw_ac,
            "ticks_to_impact": ticks_to_impact,
            "min_altitude_above_ground_m": min_alt,
            "max_speed_m_s": max_speed,
            "penetrated_ground": min_alt < -1e-2,
            "thrust_n_end": d_end["thrust_n"],
            "free_assembly_derived_end": fa,
            "free_events": free_events,
        },
    }));
}

fn evidence_collision_and_control_and_determinism() {
    // --- assembly collision
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id": 2, "op": "add_part", "def": "tank_steel_kerolox", "position_local_m": [6.0, 0.0, 0.0]}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let pkg = pkg_from_craft(r["craft"].clone(), "asm_collision");
    let run_collision = || -> Value {
        let mut sim = sim_from_pkg(pkg.clone(), |sc| {
            sc["entities"][0]["pos"] = json!({"x": R_EARTH + 300.0, "y": 0.0, "z": 0.0});
            sc["domains"]["flight_control"]["enabled"] = json!(false);
            sc["domains"]["propulsion"]["enabled"] = json!(false);
        });
        step(&mut sim, 1);
        let d_init = derived(&mut sim, 1);
        let dir = (vec3(&d_init["assemblies"][1]["position_frame_m"]) - vec3(&d_init["position_frame_m"])).normalized();
        if let Some(e) = sim.world.state.get_mut(1) {
            e.body.vel = dir * 12.0;
            e.tags.remove("launch_clamp");
        }
        let d0 = derived(&mut sim, 1);
        let (p0, _) = total_momentum(&d0);
        let mut hit_tick = 0u64;
        let mut ev_hit = Value::Null;
        for i in 0..200u64 {
            step(&mut sim, 1);
            if let Some(ev) = events(&mut sim).into_iter().find(|e| e["kind"] == "AssemblyCollision" && e["data"]["b_kind"] == json!("assembly")) {
                hit_tick = i + 1;
                ev_hit = ev;
                break;
            }
        }
        assert!(!ev_hit.is_null(), "collision not detected");
        let d = derived(&mut sim, 1);
        let (p1, _) = total_momentum(&d);
        let tan0 = Vec3::new(0.0, p0.y, p0.z);
        let tan1 = Vec3::new(0.0, p1.y, p1.z);
        json!({
            "hit_tick": hit_tick,
            "initial_velocity_primary_m_s": 12.0,
            "derived_before": derived_brief(&d0),
            "derived_after": derived_brief(&d),
            "collision_event": ev_hit,
            "tangential_momentum_before": [tan0.x, tan0.y, tan0.z],
            "tangential_momentum_after": [tan1.x, tan1.y, tan1.z],
            "tangential_momentum_diff": (tan1 - tan0).norm(),
            "radial_momentum_before": p0.x,
            "radial_momentum_after": p1.x,
            "events": events(&mut sim),
        })
    };
    let c1 = run_collision();
    let c2 = run_collision();
    write_json("assembly_collision_evidence.json", &json!({
        "label": "real_core_v7: primary assembly ↔ free assembly collision (broad+narrow phase capsule contact, sequential impulse)",
        "real_core": true,
        "primary_velocity_12_m_s": c1,
        "determinism": {
            "derived_after_equal": c1["derived_after"] == c2["derived_after"],
            "events_equal": c1["events"] == c2["events"],
            "hit_tick_equal": c1["hit_tick"] == c2["hit_tick"],
        },
    }));

    // --- control loss
    let pkg = pkg_from_craft(rocket_craft(), "control_loss");
    let mut sim = sim_from_pkg(pkg, |sc| { sc["domains"]["flight_control"]["enabled"] = json!(false); });
    step(&mut sim, 1);
    let d0 = derived(&mut sim, 1);
    let ctrl_uid = d0["primary_controller_uid"].as_u64().unwrap() as u32;
    damage(&mut sim, 1, 0, ctrl_uid, 1.0e9, "evidence_destroy_controller");
    let d = derived(&mut sim, 1);
    let send_input = exec_brief(&mut sim, "core-evidence", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: Some(1.0), yaw: Some(1.0), roll: Some(1.0) });
    let stage = exec_brief(&mut sim, "core-evidence", Command::ActivateNextStage { entity: 1 });
    step(&mut sim, 5);
    let d2 = derived(&mut sim, 1);
    let evs = events(&mut sim);
    write_json("control_loss_evidence.json", &json!({
        "label": "real_core_v7: primary controller destroyed → no controlled assembly, SendInput rejected, zero thrust",
        "real_core": true,
        "derived_before": derived_brief(&d0),
        "derived_after_controller_destroyed": derived_brief(&d),
        "send_input_result": send_input,
        "activate_next_stage_result": stage,
        "derived_after_5_more_ticks": derived_brief(&d2),
        "saw_structural_breakup": evs.iter().any(|e| e["kind"] == "StructuralBreakup"),
        "events_v7": evs.iter().filter(|e| matches!(e["kind"].as_str(), Some("PartDamaged" | "PartDestroyed" | "Explosion" | "StructuralBreakup" | "ComponentSeparated" | "AssemblyCollision" | "GroundContact"))).cloned().collect::<Vec<_>>(),
    }));

    // --- determinism: 400-tick drop & impact
    let pkg = pkg_from_craft(rocket_craft(), "det");
    let run = || -> (String, String, Vec<String>, Value) {
        let mut sim = sim_from_pkg(pkg.clone(), |sc| {
            sc["entities"][0]["pos"] = json!({"x": R_EARTH + 90.0, "y": 0.0, "z": 0.0});
            sc["entities"][0]["vel"] = json!({"x": -28.0, "y": 2.0, "z": 0.0});
            sc["entities"][0]["ang_vel"] = json!({"x": 0.0, "y": 0.4, "z": 0.2});
            sc["domains"]["flight_control"]["enabled"] = json!(false);
            sc["domains"]["propulsion"]["enabled"] = json!(false);
        });
        step(&mut sim, 400);
        let evs = events(&mut sim);
        let kinds: Vec<String> = evs.iter().filter(|e| matches!(e["kind"].as_str(), Some("PartDamaged" | "PartDestroyed" | "Explosion" | "StructuralBreakup" | "ComponentSeparated" | "AssemblyCollision" | "GroundContact")))
            .map(|e| format!("{}:{}:{}", e["tick"], e["kind"], e["message"])).collect();
        (format!("{:016x}", sim.state_hash()), format!("{:016x}", sim.events_hash()), kinds, derived(&mut sim, 1))
    };
    let (sh1, eh1, k1, d1) = run();
    let (sh2, eh2, k2, d2) = run();
    write_json("determinism_evidence.json", &json!({
        "label": "real_core_v7: 400-tick drop + ground impact determinism",
        "real_core": true,
        "run1": {"state_hash": sh1, "events_hash": eh1},
        "run2": {"state_hash": sh2, "events_hash": eh2},
        "state_hash_equal": sh1 == sh2,
        "events_hash_equal": eh1 == eh2,
        "event_stream_equal": k1 == k2,
        "derived_assemblies_equal": d1["assemblies"] == d2["assemblies"],
        "derived": derived_brief(&d1),
        "events_v7": k1,
    }));
}

fn evidence_perf() {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let mut craft = r["craft"].clone();
    for i in 0..10 {
        let r = cs(&mut ed, json!({"id": 100 + i, "op": "add_part", "def": "tank_steel_kerolox", "position_local_m": [8.0 + 3.0 * (i as f64), 0.0, 0.0]}));
        assert_eq!(r["ok"], json!(true), "{r}");
        craft = r["craft"].clone();
    }
    let pkg = pkg_from_craft(craft, "perf");
    let mut sim = sim_from_pkg(pkg, |sc| {
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + 120.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": -15.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
        sc["domains"]["propulsion"]["enabled"] = json!(false);
    });
    let d0 = derived(&mut sim, 1);
    let n_asm = d0["assemblies"].as_array().unwrap().len();
    let t0 = Instant::now();
    step(&mut sim, 500);
    let wall = t0.elapsed().as_secs_f64();
    let d = derived(&mut sim, 1);
    let alive = d["assemblies"].as_array().unwrap().iter().filter(|a| a["alive"] == json!(true)).count();
    let line = format!("V7_PERF assemblies={} ticks=500 wall_s={:.4} us_per_tick={:.1} alive_at_end={}", n_asm, wall, wall * 1e6 / 500.0, alive);
    println!("{line}");
    std::fs::write(out_dir().join("perf_v7.log"), format!("{line}\n")).unwrap();
    write_json("perf_v7.json", &json!({
        "label": "real_core_v7: 11 assemblies × 500 ticks perf log",
        "real_core": true,
        "assemblies": n_asm, "ticks": 500,
        "wall_seconds": wall, "us_per_tick": wall * 1e6 / 500.0,
        "alive_at_end": alive,
        "log_line": line,
    }));
}

/// Build a real-core fixture package for the real-window UI evidence: horizontal drop of a
/// wide tank between controller and engine; tank touches ground first → destroyed → Plan A split.
fn build_real_ui_fixture() {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id": 2, "op": "add_part", "def": "tank_steel_kerolox", "attach_to": {"uid": 0, "node": "bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id": 3, "op": "add_part", "def": "engine_kerolox_liquid", "attach_to": {"uid": 1, "node": "bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    // make the tank the widest part so a horizontal drop touches the tank only
    let r = cs(&mut ed, json!({"id": 4, "op": "set_geometry", "uid": 1, "r_top_m": 1.85, "r_bottom_m": 1.85}));
    println!("set_geometry tank wide: {}", &r["ok"]);
    let mut pkg = pkg_from_craft(r["craft"].clone(), "ui_fixture");
    pkg["craft"]["name"] = json!("Structural v7 Breakup Demo");
    // horizontal attitude: world Z 90° * default launch upright
    let att = &pkg["scenario"]["entities"][0]["attitude"];
    let q_def = Quat { w: att["w"].as_f64().unwrap(), x: att["x"].as_f64().unwrap(), y: att["y"].as_f64().unwrap(), z: att["z"].as_f64().unwrap() };
    let qz = Quat { w: 0.7071067811865476, x: 0.0, y: 0.0, z: 0.7071067811865476 };
    let q_new = qz.mul(q_def).normalize();
    let mut variants: Vec<(f64, f64, f64, f64)> = vec![
        (18.0, 0.0, 3.0, 1.85),
        (18.0, 0.0, 4.0, 2.0),
        (25.0, -2.0, 3.0, 2.2),
    ];
    let mut best: Option<(Value, Value)> = None;
    for (alt, vx, spin, r_tank) in variants.drain(..) {
        let mut ed2 = CraftEditor::new();
        let r = cs(&mut ed2, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
        assert_eq!(r["ok"], json!(true));
        let r = cs(&mut ed2, json!({"id": 2, "op": "add_part", "def": "tank_steel_kerolox", "attach_to": {"uid": 0, "node": "bottom"}}));
        assert_eq!(r["ok"], json!(true));
        let r = cs(&mut ed2, json!({"id": 3, "op": "add_part", "def": "engine_kerolox_liquid", "attach_to": {"uid": 1, "node": "bottom"}}));
        assert_eq!(r["ok"], json!(true));
        let r = cs(&mut ed2, json!({"id": 4, "op": "set_geometry", "uid": 1, "r_top_m": r_tank, "r_bottom_m": r_tank}));
        if r["ok"] != json!(true) { continue; }
        let mut p = pkg_from_craft(r["craft"].clone(), "ui_variant");
        p["craft"]["name"] = json!("Structural v7 Breakup Demo");
        let sc = &mut p["scenario"];
        sc["name"] = json!("structural_v7_drop");
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + alt, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": vx, "y": 0.0, "z": 0.0});
        sc["entities"][0]["attitude"] = json!({"w": q_new.w, "x": q_new.x, "y": q_new.y, "z": q_new.z});
        sc["entities"][0]["ang_vel"] = json!({"x": 0.0, "y": spin, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
        sc["domains"]["propulsion"]["enabled"] = json!(false);
        sc["domains"]["atmosphere"]["aero_model"] = json!("legacy");
        let scenario: Scenario = serde_json::from_value(sc.clone()).unwrap();
        let mut sim = Simulation::new(&scenario).unwrap();
        let mut saw_break = false;
        let mut tick_break = 0u64;
        for i in 0..500u64 {
            let _ = sim.execute("probe", Command::Step { ticks: 1 });
            let evs = events(&mut sim);
            if let Some(ev) = evs.iter().find(|e| e["kind"] == "StructuralBreakup") {
                saw_break = true;
                tick_break = ev["tick"].as_u64().unwrap_or(i + 1);
                break;
            }
        }
        println!("fixture variant alt={alt} vx={vx} spin={spin} r_tank={r_tank}: breakup={saw_break} tick={tick_break}");
        if saw_break {
            let evs = events(&mut sim);
            println!("  events: {}", evs.iter().map(|e| format!("{}@{}", e["kind"], e["tick"])).collect::<Vec<_>>().join(", "));
            best = Some((p, json!({"altitude_m": alt, "vx": vx, "spin_y": spin, "tank_radius_m": r_tank, "breakup_tick": tick_break})));
            break;
        }
    }
    if let Some((pkg_out, meta)) = best {
        let text = serde_json::to_string_pretty(&pkg_out).unwrap() + "\n";
        std::fs::write("fixtures/crafts/structural_v7.pcwcraft.json", text).unwrap();
        write_json("fixture_probe.json", &json!({
            "label": "real_core_v7 fixture probe (wide tank horizontal drop)",
            "real_core": true,
            "package": "fixtures/crafts/structural_v7.pcwcraft.json",
            "probe": meta,
        }));
        println!("wrote fixtures/crafts/structural_v7.pcwcraft.json");
    } else {
        write_json("fixture_probe.json", &json!({
            "label": "real_core_v7 fixture probe (wide tank horizontal drop)",
            "real_core": true,
            "breakup_seen": false,
            "note": "no variant triggered tank-only ground destruction; UI real-core screenshot uses launch/overlay evidence only",
        }));
        println!("fixture probe: no breakup variant found");
    }
}

fn main() {
    evidence_structural_breakup();
    evidence_free6dof();
    evidence_collision_and_control_and_determinism();
    evidence_perf();
    build_real_ui_fixture();
}
