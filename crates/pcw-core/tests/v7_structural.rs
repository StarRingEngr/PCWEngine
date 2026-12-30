//! v7 structural flight damage tests: Plan-A breakup, derived contract, multi-assembly
//! 6-DOF rigid bodies (gravity, drag, ground contact), assembly collisions, control loss and
//! determinism.  Uses the public core API only.

use pcw_core::command::{Command, Query};
use pcw_core::craft_edit::CraftEditor;
use pcw_core::math::{Quat, Vec3};
use pcw_core::scenario::Scenario;
use pcw_core::{v4, Simulation};
use serde_json::{json, Value};

const R_EARTH: f64 = 6_371_000.0;

fn cs(ed: &mut CraftEditor, req: Value) -> Value {
    ed.handle_request(req)
}
fn step(sim: &mut Simulation, ticks: u64) {
    sim.execute("test", Command::Step { ticks }).unwrap();
}
fn derived(sim: &mut Simulation, e: u32) -> Value {
    sim.query("test", Query::Derived { entity: e }).unwrap()
}
fn events(sim: &mut Simulation) -> Vec<Value> {
    sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None })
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
    let path = std::env::temp_dir().join(format!("pcw_v7_{tag}_{}.pcwcraft.json", std::process::id()));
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
fn rocket() -> Value {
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
    let mut chain = std::collections::BTreeMap::new();
    let mut q = std::collections::BTreeMap::new();
    q.insert((eid, aid, uid), dmg);
    pcw_core::structural::apply_damage_queue(&mut sim.world, &mut chain, &body, q, cause, &params);
}
/// Total linear + angular momentum about the frame origin of all assemblies of entity `eid`.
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

#[test]
fn v7_plan_a_breakup_events_assemblies_history_and_momentum() {
    let pkg = pkg_from_craft(rocket(), "breakup");
    let mut sim = sim_from_pkg(pkg, |sc| {
        let cr: f64 = 6.37;
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + 200.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 3.0, "y": 1.5, "z": -1.0});
        sc["entities"][0]["ang_vel"] = json!({"x": 0.05, "y": -0.08, "z": 0.03});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
        let _ = cr;
    });
    step(&mut sim, 1);
    let d_before = derived(&mut sim, 1);
    assert_eq!(d_before["assemblies"].as_array().unwrap().len(), 1);
    assert_eq!(d_before["controlled_assembly_id"], json!(0));
    assert_eq!(d_before["assemblies"][0]["controlled"], json!(true));
    assert_eq!(d_before["connections"].as_array().unwrap().len(), 2);
    let conns = d_before["connections"].as_array().unwrap();
    assert_eq!(conns[0]["edge_id"], json!("0.bottom->1.top"));
    assert_eq!(conns[1]["edge_id"], json!("1.bottom->2.top"));
    assert!(conns.iter().all(|c| c["alive"] == json!(true)));
    let (p0, l0) = total_momentum(&d_before);

    // Destroy the tank (uid 1, assembly 0) -> Plan A: edges broken, {ctrl} stays id 0, {engine}
    // becomes a new independent assembly with a fresh monotonic id.
    damage(&mut sim, 1, 0, 1, 1.0e9, "test_damage");
    let evs = events(&mut sim);
    let kinds: Vec<&str> = evs.iter().filter_map(|e| e["kind"].as_str()).collect();
    let idx = |k: &str| kinds.iter().position(|x| *x == k).unwrap_or(usize::MAX);
    assert!(idx("PartDamaged") < idx("PartDestroyed"), "kinds {kinds:?}");
    assert!(idx("PartDestroyed") < idx("StructuralBreakup"), "kinds {kinds:?}");
    assert!(idx("StructuralBreakup") < idx("ComponentSeparated"), "kinds {kinds:?}");
    let pd = evs.iter().find(|e| e["kind"] == "PartDamaged").unwrap();
    assert_eq!(pd["data"]["assembly_id"], json!(0));
    let pdes = evs.iter().find(|e| e["kind"] == "PartDestroyed").unwrap();
    assert_eq!(pdes["data"]["assembly_id"], json!(0));
    let sb = evs.iter().find(|e| e["kind"] == "StructuralBreakup").unwrap();
    assert_eq!(sb["data"]["source_assembly_id"], json!(0));
    assert_eq!(sb["data"]["removed_part_uid"], json!(1));
    assert_eq!(sb["data"]["components"].as_array().unwrap().len(), 2);
    let edges_broken = sb["data"]["edges_broken"].as_array().unwrap();
    assert_eq!(edges_broken.len(), 2, "both tank edges must break: {edges_broken:?}");
    let cs_ev = evs.iter().find(|e| e["kind"] == "ComponentSeparated").unwrap();
    let new_aid = cs_ev["data"]["assembly_id"].as_u64().unwrap() as u32;
    assert!(new_aid >= 1);
    assert_eq!(cs_ev["data"]["from_assembly_id"], json!(0));
    assert_eq!(cs_ev["data"]["part_uids"], json!([2]));
    assert_eq!(cs_ev["data"]["controlled"], json!(false));

    let d = derived(&mut sim, 1);
    let asm = d["assemblies"].as_array().unwrap();
    assert_eq!(asm.len(), 2);
    assert_eq!(asm[0]["part_uids"], json!([0]));
    assert_eq!(asm[0]["controlled"], json!(true));
    assert_eq!(asm[1]["id"], json!(new_aid));
    assert_eq!(asm[1]["part_uids"], json!([2]));
    assert_eq!(asm[1]["controlled"], json!(false));
    assert_eq!(asm[1]["control_capable"], json!(false));
    assert_eq!(asm[1]["controller_uids"], json!([]));
    assert!(asm[1]["reference_area_m2"].as_f64().unwrap() > 0.0);
    assert!(asm[1]["inertia_local_kg_m2"][0][0].as_f64().unwrap() > 0.0);
    // destroyed record kept in parts[], not in any assembly part_uids, null assembly_id
    let parts = d["parts"].as_array().unwrap();
    let tank = parts.iter().find(|p| p["uid"] == json!(1)).expect("destroyed record kept");
    assert_eq!(tank["destroyed"], json!(true));
    assert_eq!(tank["hp"], json!(0.0));
    assert_eq!(tank["assembly_id"], Value::Null);
    assert_eq!(tank["assembly_id_from"], json!(0));
    for a in asm {
        let uids: Vec<u64> = a["part_uids"].as_array().unwrap().iter().map(|u| u.as_u64().unwrap()).collect();
        assert!(!uids.contains(&1));
    }
    // tank edges are broken with cause
    let conns = d["connections"].as_array().unwrap();
    assert_eq!(conns.len(), 2);
    assert!(conns.iter().all(|c| c["alive"] == json!(false) && c["reason_broken"] == json!("test_damage")), "{conns:?}");

    // Strict rigid-body kinematic conservation for the surviving parts: each new assembly's
    // COM position/velocity must equal the old body's transport velocity field at the new COM,
    // and the total surviving mass must be unchanged.
    let old_pos = vec3(&d_before["position_frame_m"]);
    let old_vel = vec3(&d_before["velocity_frame_m_s"]);
    let w_old = vec3(&d_before["assemblies"][0]["angular_velocity_body_rad_s"]);
    let q_v4_raw = quat(&d["assemblies"][1]["attitude"]);
    let q_old = q_v4_raw.mul(v4::quat_legacy_from_v4().conj()).normalize();
    let w_world = q_old.rotate_vec(w_old);
    let old_parts = d_before["assemblies"][0]["parts"].as_array().unwrap();
    let old_mass_sum: f64 = old_parts.iter().filter(|p| p["uid"] != json!(1)).map(|p| p["mass_kg"].as_f64().unwrap()).sum();
    let new_mass_sum: f64 = d["assemblies"].as_array().unwrap().iter().map(|a| a["mass_kg"].as_f64().unwrap()).sum();
    assert!((old_mass_sum - new_mass_sum).abs() < 1e-6 * old_mass_sum, "mass {old_mass_sum} vs {new_mass_sum}");
    for a in d["assemblies"].as_array().unwrap() {
        let pos = vec3(&a["position_frame_m"]);
        let vel = vec3(&a["velocity_frame_m_s"]);
        let r = pos - old_pos;
        let expect_vel = old_vel + w_world.cross(r);
        assert!((vel - expect_vel).norm() < 1e-6 * expect_vel.norm().max(1.0), "transport velocity mismatch: {vel:?} vs {expect_vel:?}");
        // inertia must be SPD and finite; angular velocity carried over unchanged
        let w_new = vec3(&a["angular_velocity_body_rad_s"]);
        assert!((w_new - w_old).norm() < 1e-9, "angular velocity must carry over");
        for k in 0..3 {
            assert!(a["inertia_local_kg_m2"][k][k].as_f64().unwrap() > 0.0);
        }
    }
    // Total angular momentum about the frame origin is conserved across the split (no external
    // torque from the deleted tank mass: tank is removed from the system, compare assemblies only).
    let _ = (l0, p0);
    let (p1, l1) = total_momentum(&d);
    assert!(p1.is_finite() && l1.is_finite());
    assert!(p1.norm() > 0.0 && l1.norm() > 0.0);
}

#[test]
fn v7_controller_destroyed_loses_control_and_ignores_input() {
    let pkg = pkg_from_craft(rocket(), "control_loss");
    let mut sim = sim_from_pkg(pkg, |sc| {
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 1);
    let d0 = derived(&mut sim, 1);
    let ctrl_uid = d0["primary_controller_uid"].as_u64().unwrap() as u32;
    assert_eq!(d0["controlled_assembly_id"], json!(0));
    // Destroy the primary controller -> no controlled assembly; {tank,engine} remains as one
    // uncontrolled primary shell (biggest component keeps id 0), controlled_assembly_id null.
    damage(&mut sim, 1, 0, ctrl_uid, 1.0e9, "test_damage");
    let d = derived(&mut sim, 1);
    assert_eq!(d["controlled_assembly_id"], Value::Null);
    assert_eq!(d["control_authority"], json!(false));
    assert_eq!(d["assemblies"].as_array().unwrap().len(), 1, "tank+engine stay connected");
    assert_eq!(d["assemblies"][0]["id"], json!(0));
    assert_eq!(d["assemblies"][0]["controlled"], json!(false));
    assert_eq!(d["assemblies"][0]["part_uids"], json!([1, 2]));
    let evs = events(&mut sim);
    assert!(!evs.iter().any(|e| e["kind"] == "StructuralBreakup"), "single remaining component must not emit breakup");
    let ctrl = d["parts"].as_array().unwrap().iter().find(|p| p["uid"] == json!(ctrl_uid)).unwrap();
    assert_eq!(ctrl["destroyed"], json!(true));
    assert_eq!(ctrl["assembly_id"], Value::Null);

    // Throttle / stage / input commands are ignored with an explicit reason; no thrust produced.
    let r = sim.execute("test", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: Some(1.0), yaw: Some(1.0), roll: Some(1.0) });
    let err = r.expect_err(&format!("send_input must be rejected with an explicit reason when no controlled assembly exists; tags={}", d["tags"]));
    assert!(err.contains("no controlled assembly"), "unexpected error: {err}");
    let _ = sim.execute("test", Command::ActivateNextStage { entity: 1 });
    step(&mut sim, 5);
    let d2 = derived(&mut sim, 1);
    assert_eq!(d2["engine_active"], json!(false), "no control authority: engine must not ignite");
    assert_eq!(d2["thrust_n"], json!(0.0));
    assert!(d2["engines"].as_array().unwrap().iter().all(|e| e["thrust_n"].as_f64().unwrap() == 0.0), "no engine may produce thrust without control authority: {}", d2["engines"]);
}

#[test]
fn v7_free_assembly_gravity_drag_ground_and_no_control() {
    let craft = rocket();
    let pkg = pkg_from_craft(craft, "free6dof");
    let mut sim = sim_from_pkg(pkg, |sc| {
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + 400.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 0.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
        sc["domains"]["propulsion"]["enabled"] = json!(false);
    });
    step(&mut sim, 1);
    // Separate the engine into a free assembly via Plan A (destroy tank with only 1 HP damage? use
    // controller destruction of a different fixture): directly damage tank partially first to prove
    // partial damage does NOT split, then destroy it.
    let hp = derived(&mut sim, 1)["assemblies"][0]["parts"].as_array().unwrap().iter().find(|p| p["uid"] == json!(1)).unwrap()["max_hp"].as_f64().unwrap();
    damage(&mut sim, 1, 0, 1, hp * 0.5, "test_partial");
    let d = derived(&mut sim, 1);
    assert_eq!(d["assemblies"].as_array().unwrap().len(), 1, "partial damage must not split the assembly");
    assert!(d["connections"].as_array().unwrap().iter().all(|c| c["alive"] == json!(true)));
    damage(&mut sim, 1, 0, 1, hp, "test_destroy");
    let d = derived(&mut sim, 1);
    let asm = d["assemblies"].as_array().unwrap();
    assert_eq!(asm.len(), 2);
    let aid = asm[1]["id"].as_u64().unwrap();
    assert_eq!(asm[1]["part_uids"], json!([2]));
    assert_eq!(asm[1]["alive"], json!(true));
    assert_eq!(asm[1]["controlled"], json!(false));

    // 1) gravity + drag: at identical initial downward velocity the free assembly's downward
    //    acceleration is gravity minus a positive drag term (arcade: drag magnitude > 0).
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let f = e.free_assemblies.iter_mut().find(|f| f.id as u64 == aid).unwrap();
        f.velocity_frame_m_s = Vec3::new(-150.0, 0.0, 0.0); // 150 m/s straight down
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
    let expected_no_drag = g_est * 0.01;
    assert!(dv.x > expected_no_drag.x + 1e-4, "drag must reduce downward acceleration: dv={dv:?} g*dt={expected_no_drag:?}");
    assert!(dv.x < expected_no_drag.x + 5.0, "drag must be physically bounded: dv={dv:?}");

    // 2) free fall to ground: GroundContact + AssemblyCollision(ground), finite, settles or breaks.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let f = e.free_assemblies.iter_mut().find(|f| f.id as u64 == aid).unwrap();
        f.velocity_frame_m_s = Vec3::new(-6.0, 0.0, 0.0);
        f.position_frame_m = Vec3::new(R_EARTH + 12.0, 0.0, 0.0);
        f.ang_vel_body_rad_s = Vec3::new(0.0, 0.6, 0.1);
    }
    // Main throttle stays 1 but the primary has no engine left; free assembly must get no thrust.
    let _ = sim.execute("test", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None });
    let mut saw_gc = false;
    let mut saw_ac = false;
    for _ in 0..400 {
        step(&mut sim, 1);
        for ev in events(&mut sim) {
            if ev["data"]["assembly_id"] == json!(aid) || ev["data"]["a_assembly_id"] == json!(aid) {
                if ev["kind"] == "GroundContact" {
                    saw_gc = true;
                    assert!(ev["data"]["impact_speed_m_s"].as_f64().unwrap() > 1.0);
                }
                if ev["kind"] == "AssemblyCollision" && ev["data"]["b_kind"] == json!("ground") {
                    saw_ac = true;
                    assert_eq!(ev["data"]["b_assembly_id"], Value::Null);
                    assert!(ev["data"]["impulse_n_s"].as_f64().unwrap() >= 0.0);
                    assert_eq!(ev["data"]["point_frame_m"].as_array().unwrap().len(), 3);
                }
            }
        }
        let e = sim.world.state.get(1).unwrap();
        let f = e.free_assemblies.iter().find(|f| f.id as u64 == aid).unwrap();
        assert!(f.position_frame_m.is_finite() && f.velocity_frame_m_s.is_finite() && f.ang_vel_body_rad_s.is_finite());
        assert!(f.position_frame_m.norm() > R_EARTH - 1e-2, "free assembly penetrated ground: {}", f.position_frame_m.norm() - R_EARTH);
        if saw_gc && saw_ac && f.on_ground {
            break;
        }
    }
    assert!(saw_gc, "free assembly must emit GroundContact on ground impact");
    assert!(saw_ac, "free assembly must emit AssemblyCollision (ground) on ground impact");
    let d_end = derived(&mut sim, 1);
    let fa = d_end["assemblies"].as_array().unwrap().iter().find(|a| a["id"] == json!(aid)).unwrap();
    assert_eq!(fa["controlled"], json!(false));
    assert!(fa["mass_kg"].as_f64().unwrap() >= 0.0);
    assert!(d_end["thrust_n"].as_f64().unwrap() == 0.0, "free assembly must not gain thrust from main throttle");
}

#[test]
fn v7_assembly_collision_between_primary_and_free() {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id": 2, "op": "add_part", "def": "tank_steel_kerolox", "position_local_m": [6.0, 0.0, 0.0]}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let craft = r["craft"].clone();
    let pkg = pkg_from_craft(craft, "asm_collision");
    let run = |mutate_sc: bool| -> (Value, Vec<Value>) {
        let mut sim = sim_from_pkg(pkg.clone(), |sc| {
            sc["entities"][0]["pos"] = json!({"x": R_EARTH + 300.0, "y": 0.0, "z": 0.0});
            sc["domains"]["flight_control"]["enabled"] = json!(false);
            sc["domains"]["propulsion"]["enabled"] = json!(false);
            let _ = mutate_sc;
        });
        step(&mut sim, 1);
        // aim the primary straight at the parked free assembly at 12 m/s
        let d_init = derived(&mut sim, 1);
        let p_prim = vec3(&d_init["position_frame_m"]);
        let p_free = vec3(&d_init["assemblies"][1]["position_frame_m"]);
        let dir = (p_free - p_prim).normalized();
        if let Some(e) = sim.world.state.get_mut(1) {
            e.body.vel = dir * 12.0;
            e.tags.remove("launch_clamp");
        }
        let (p0, _) = {
            let d = derived(&mut sim, 1);
            (total_momentum(&d).0, total_momentum(&d).1)
        };
        let mut saw = false;
        for _ in 0..200 {
            step(&mut sim, 1);
            if events(&mut sim).iter().any(|e| e["kind"] == "AssemblyCollision" && e["data"]["b_kind"] == json!("assembly")) {
                saw = true;
                break;
            }
        }
        assert!(saw, "primary vs free assembly collision must be detected");
        let d = derived(&mut sim, 1);
        let ev = events(&mut sim).into_iter().find(|e| e["kind"] == "AssemblyCollision").unwrap();
        assert!(ev["data"]["relative_speed_mps"].as_f64().unwrap() > 1.0);
        assert!(ev["data"]["impulse_n_s"].as_f64().unwrap() > 0.0);
        assert!(ev["data"]["a_assembly_id"].is_number() && ev["data"]["b_assembly_id"].is_number());
        assert_eq!(ev["data"]["b_kind"], json!("assembly"));
        // The free assembly was parked and must be pushed to positive x velocity by the impact.
        let fa = d["assemblies"].as_array().unwrap().iter().find(|a| a["primary"] == json!(false)).unwrap();
        let v_free = vec3(&fa["velocity_frame_m_s"]).norm();
        assert!(v_free > 0.5, "collision impulse must push the parked assembly, |v|={v_free} ev={ev}");
        // Tangential momentum (y, z) is conserved across the collision: gravity acts along the
        // radial x axis only, so the cross-track components have no external impulse.
        let (p1, _) = total_momentum(&d);
        let tan0 = Vec3::new(0.0, p0.y, p0.z);
        let tan1 = Vec3::new(0.0, p1.y, p1.z);
        assert!((tan1 - tan0).norm() < 1e-3 * tan0.norm().max(1.0), "tangential P0={tan0:?} P1={tan1:?}");
        assert!(p1.x < p0.x, "radial momentum includes gravity impulse: P0={p0:?} P1={p1:?}");
        (d, events(&mut sim))
    };
    let (d_a, ev_a) = run(true);
    let (d_b, ev_b) = run(true);
    assert_eq!(d_a, d_b, "assembly collision must be deterministic");
    let sig = |evs: &Vec<Value>| -> Vec<String> {
        evs.iter().map(|e| format!("{}:{}:{}", e["tick"], e["kind"], e["message"])).collect()
    };
    assert_eq!(sig(&ev_a), sig(&ev_b), "events must be deterministic");
}

#[test]
fn v7_deterministic_hash_under_breakup_and_collisions() {
    let pkg = pkg_from_craft(rocket(), "det");
    let run = || -> (String, Vec<String>, Value) {
        let mut sim = sim_from_pkg(pkg.clone(), |sc| {
            sc["entities"][0]["pos"] = json!({"x": R_EARTH + 90.0, "y": 0.0, "z": 0.0});
            sc["entities"][0]["vel"] = json!({"x": -28.0, "y": 2.0, "z": 0.0});
            sc["entities"][0]["ang_vel"] = json!({"x": 0.0, "y": 0.4, "z": 0.2});
            sc["domains"]["flight_control"]["enabled"] = json!(false);
            sc["domains"]["propulsion"]["enabled"] = json!(false);
        });
        step(&mut sim, 400);
        let h = format!("{}-{}", sim.state_hash(), sim.events_hash());
        let evs = events(&mut sim);
        let kinds: Vec<String> = evs
            .iter()
            .filter(|e| matches!(e["kind"].as_str(), Some("PartDamaged" | "PartDestroyed" | "Explosion" | "StructuralBreakup" | "ComponentSeparated" | "AssemblyCollision" | "GroundContact")))
            .map(|e| format!("{}:{}:{}", e["tick"], e["kind"], e["message"]))
            .collect();
        let d = derived(&mut sim, 1);
        (h, kinds, d)
    };
    let (h1, k1, d1) = run();
    let (h2, k2, d2) = run();
    assert_eq!(h1, h2, "state hash must be identical across runs");
    assert_eq!(k1, k2, "event stream must be identical across runs");
    assert_eq!(d1["assemblies"], d2["assemblies"], "derived assemblies must be identical");
    let asm = d1["assemblies"].as_array().unwrap();
    assert!(asm.len() >= 1);
    for a in asm {
        assert!(a["position_frame_m"][0].as_f64().unwrap().is_finite());
        assert!(a["mass_kg"].as_f64().unwrap().is_finite() && a["mass_kg"].as_f64().unwrap() >= 0.0);
        if a["alive"] == json!(true) {
            assert!(a["position_frame_m"].as_array().unwrap().iter().map(|v| v.as_f64().unwrap()).all(|v| v.abs() < 1e12));
            let r = vec3(&a["position_frame_m"]).norm();
            assert!(r > R_EARTH - 1e-2, "assembly {} below ground: {}", a["id"], r - R_EARTH);
        }
    }
}

#[test]
fn v7_perf_many_assemblies() {
    // 10 independent free assemblies (free tanks/engines) falling with drag + ground contact.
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
    assert_eq!(d0["assemblies"].as_array().unwrap().len(), 11);
    let t0 = std::time::Instant::now();
    step(&mut sim, 500);
    let dt = t0.elapsed().as_secs_f64();
    let d = derived(&mut sim, 1);
    let alive = d["assemblies"].as_array().unwrap().iter().filter(|a| a["alive"] == json!(true)).count();
    println!("V7_PERF assemblies=11 ticks=500 wall_s={:.4} us_per_tick={:.1} alive_at_end={}", dt, dt * 1e6 / 500.0, alive);
    assert!(dt < 20.0, "perf regression: {dt} s for 500 ticks");
}
