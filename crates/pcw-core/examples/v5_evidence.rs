//! Reproducible v5 evidence generator.
//! Run from the repository root: `cargo run -p pcw-core --example v5_evidence`
//! Writes real outputs from CraftEditor / Simulation into `reports/core/v5/`.

use pcw_core::command::{Command, Query};
use pcw_core::craft_edit::CraftEditor;
use pcw_core::math::Vec3;
use pcw_core::scenario::Scenario;
use pcw_core::{v4, Simulation};
use serde_json::{json, Value};
use std::path::PathBuf;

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
fn part<'a>(state: &'a Value, uid: u64) -> &'a Value {
    state["craft"]["parts"]
        .as_array()
        .unwrap()
        .iter()
        .find(|p| p["uid"] == json!(uid))
        .unwrap()
}
fn part_brief(p: &Value) -> Value {
    json!({
        "uid": p["uid"], "def": p["def"], "kind": p["kind"],
        "parent": p["parent"], "parent_node": p["parent_node"], "attach_node": p["attach_node"],
        "position_local_m": p["position_local_m"], "r_top_m": p["r_top_m"], "r_bottom_m": p["r_bottom_m"],
        "height_m": p["height_m"], "color": p["color"], "fill": p["fill"]
    })
}
fn summary(s: &Value) -> Value {
    let parts: Vec<Value> = s["craft"]["parts"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|p| {
            let uid = p["uid"].as_u64().unwrap_or(0);
            let ap = s["analysis"]["parts"]
                .as_array()
                .and_then(|a| a.iter().find(|x| x["uid"] == json!(uid)));
            let mut v = part_brief(p);
            if let Some(ap) = ap {
                v["assembly_id"] = ap["assembly_id"].clone();
                v["node_occupancy"] = ap["node_occupancy"].clone();
                v["geometry_locks"] = ap["geometry_locks"].clone();
                v["geometry_editability"] = ap["geometry_editability"].clone();
                v["hp"] = ap["hp"].clone();
                v["alive"] = ap["alive"].clone();
            }
            v
        })
        .collect();
    json!({
        "ok": s["ok"], "revision": s["revision"], "primary_uid": s["analysis"]["primary_uid"],
        "part_count": s["analysis"]["part_count"], "total_mass_kg": s["analysis"]["total_mass_kg"],
        "dry_mass_kg": s["analysis"]["dry_mass_kg"], "wet_mass_kg": s["analysis"]["wet_mass_kg"],
        "com_local_m": s["analysis"]["com_local_m"], "assemblies": s["analysis"]["assemblies"],
        "parts": parts, "stage_plan": s["craft"]["stage_plan"], "warnings": s["validation"]["warnings"]
    })
}
fn err_summary(s: &Value) -> Value {
    json!({"ok": s["ok"], "revision": s["revision"], "error": s["error"]})
}
fn radii_summary(s: &Value) -> Value {
    let mut out = serde_json::Map::new();
    for p in s["analysis"]["parts"].as_array().cloned().unwrap_or_default() {
        let uid = p["uid"].as_u64().unwrap_or(0).to_string();
        out.insert(
            uid,
            json!({
                "r_top_m": p["r_top_m"], "r_bottom_m": p["r_bottom_m"], "height_m": p["height_m"],
                "position_local_m": p["position_local_m"], "assembly_id": p["assembly_id"],
                "node_occupancy": p["node_occupancy"], "geometry_locks": p["geometry_locks"],
                "geometry_editability": p["geometry_editability"]
            }),
        );
    }
    Value::Object(out)
}
fn write_json(dir: &PathBuf, name: &str, v: &Value) {
    let path = dir.join(name);
    std::fs::write(&path, serde_json::to_string_pretty(v).unwrap()).unwrap();
    println!("wrote {}", path.display());
}

fn new_ctrl(ed: &mut CraftEditor) {
    let r = cs(ed, json!({"id":1,"op":"new","controller":"ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "{r}");
}

fn pkg_from_craft(craft: Value, tag: &str) -> Value {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id":1,"op":"open","craft":craft}));
    assert_eq!(r["ok"], json!(true), "open craft failed {r}");
    let path = std::env::temp_dir().join(format!("pcw_v5_ev_{tag}_{}.pcwcraft.json", std::process::id()));
    let ps = path.to_string_lossy().to_string();
    let r = cs(&mut ed, json!({"id":2,"op":"save_as","path":ps}));
    assert_eq!(r["ok"], json!(true), "save failed {r}");
    let pkg: Value = serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
    let _ = std::fs::remove_file(&path);
    pkg
}

fn gen_assemblies_editor(dir: &PathBuf) {
    let mut ed = CraftEditor::new();
    let mut steps: Vec<Value> = Vec::new();
    let rec = |steps: &mut Vec<Value>, label: &str, req: Value, resp: Value, is_err: bool| {
        steps.push(json!({
            "step": label,
            "request": req,
            "result": if is_err { err_summary(&resp) } else { summary(&resp) }
        }));
    };
    let req = json!({"id":1,"op":"new","controller":"ctrl_uncrewed"});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "new controller", req, r.clone(), false);
    let base_mass = r["analysis"]["total_mass_kg"].as_f64().unwrap();
    let base_dry = r["analysis"]["dry_mass_kg"].as_f64().unwrap();
    let base_com = r["analysis"]["com_local_m"].clone();

    let req = json!({"id":2,"op":"add_part","def":"tank_steel_kerolox"});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "free add without position (rejected)", req, r.clone(), true);

    let req = json!({"id":3,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[3.0,-1.0,0.5]});
    let r = cs(&mut ed, req.clone());
    let free_tank_mass = r["analysis"]["assemblies"][1]["mass_kg"].as_f64().unwrap();
    rec(&mut steps, "free add tank with position", req, r, false);

    let req = json!({"id":4,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}});
    let r = cs(&mut ed, req.clone());
    let free_subtree_mass = r["analysis"]["assemblies"][1]["mass_kg"].as_f64().unwrap();
    rec(&mut steps, "attach engine to free tank (free subtree)", req, r, false);

    let req = json!({"id":5,"op":"move_part","uid":1,"position_local_m":[5.0,0.5,-1.0]});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "free move free root tank (subtree moves rigidly)", req, r, false);

    let req = json!({"id":6,"op":"move_part","uid":1,"attach_to":{"uid":0,"node":"bottom"}});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "snap/attach free subtree onto primary controller", req, r, false);

    let req = json!({"id":7,"op":"move_part","uid":0,"position_local_m":[1.0,1.0,1.0]});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "free move primary controller (rejected)", req, r, true);

    let req = json!({"id":8,"op":"detach_part","uid":2});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "detach engine only", req, r, false);

    let req = json!({"id":9,"op":"detach_part","uid":2});
    let r = cs(&mut ed, req.clone());
    let noop_rev = r["revision"].clone();
    rec(&mut steps, "detach already parentless (success no-op)", req, r, false);

    let req = json!({"id":10,"op":"move_part","uid":2,"attach_to":{"uid":1,"node":"bottom"}});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "re-attach engine under tank", req, r, false);

    let req = json!({"id":11,"op":"remove_part","uid":1});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "default remove middle tank (child engine becomes free root, position kept)", req, r, false);

    let req = json!({"id":12,"op":"undo"});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "undo restores removed tank and connections", req, r, false);

    let req = json!({"id":13,"op":"remove_part","uid":0,"cascade":true});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "remove primary controller even with cascade (rejected)", req, r, true);

    let req = json!({"id":14,"op":"remove_part","uid":1,"cascade":true});
    let r = cs(&mut ed, req.clone());
    rec(&mut steps, "cascade remove tank + engine subtree", req, r, false);

    // Round-trip save/reopen with multiple roots and free positions.
    let mut ed2 = CraftEditor::new();
    new_ctrl(&mut ed2);
    let _ = cs(&mut ed2, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    let _ = cs(&mut ed2, json!({"id":3,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[6.0,1.5,-2.0]}));
    let r = cs(&mut ed2, json!({"id":4,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":2,"node":"bottom"}}));
    let before = r["craft"].clone();
    let before_an = r["analysis"].clone();
    let path = std::env::temp_dir().join(format!("pcw_v5_ev_roundtrip_{}.pcwcraft.json", std::process::id()));
    let ps = path.to_string_lossy().to_string();
    let _ = cs(&mut ed2, json!({"id":5,"op":"save_as","path":ps}));
    let mut ed3 = CraftEditor::new();
    let reopened = cs(&mut ed3, json!({"id":1,"op":"open","path":ps}));
    let _ = std::fs::remove_file(&path);
    assert_eq!(reopened["ok"], json!(true), "{reopened}");
    let mut parts_equal = before["parts"].as_array().unwrap().len() == reopened["craft"]["parts"].as_array().unwrap().len();
    for (a, b) in before["parts"].as_array().unwrap().iter().zip(reopened["craft"]["parts"].as_array().unwrap().iter()) {
        for k in ["uid", "def", "parent", "parent_node", "attach_node"] {
            parts_equal &= a[k] == b[k];
        }
        parts_equal &= (vec3(&a["position_local_m"]) - vec3(&b["position_local_m"])).norm() < 1e-9;
    }
    let roundtrip = json!({
        "primary_uid_before": before["primary_uid"], "primary_uid_after": reopened["craft"]["primary_uid"],
        "part_count_before": before["parts"].as_array().unwrap().len(),
        "part_count_after": reopened["craft"]["parts"].as_array().unwrap().len(),
        "parts_parent_positions_equal": parts_equal,
        "assemblies_before": before_an["assemblies"], "assemblies_after": reopened["analysis"]["assemblies"],
        "total_mass_kg_before": before_an["total_mass_kg"], "total_mass_kg_after": reopened["analysis"]["total_mass_kg"],
        "free_assembly_mass_before": before_an["assemblies"][1]["mass_kg"],
        "free_assembly_mass_after": reopened["analysis"]["assemblies"][1]["mass_kg"]
    });

    let doc = json!({
        "evidence": "v5 multi-assembly editor contract, actual CraftEditor JSON responses",
        "editor_facts": {
            "primary_controller_mass_kg": base_mass,
            "primary_controller_dry_mass_kg": base_dry,
            "primary_controller_com_local_m": base_com,
            "free_tank_assembly_mass_kg": free_tank_mass,
            "free_tank_plus_engine_assembly_mass_kg": free_subtree_mass,
            "detach_parentless_noop_revision": noop_rev
        },
        "workflow": steps,
        "save_reopen_roundtrip": roundtrip
    });
    write_json(dir, "assemblies_editor.json", &doc);
}

fn gen_auto_resize(dir: &PathBuf) {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let _ = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    let r = cs(&mut ed, json!({"id":3,"op":"add_part","def":"ctrl_uncrewed","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let mut steps: Vec<Value> = Vec::new();
    steps.push(json!({"step":"setup ctrl0 -> tank1 -> ctrl2", "radii": radii_summary(&r), "warnings": r["validation"]["warnings"]}));

    let r1 = cs(&mut ed, json!({"id":4,"op":"set_geometry","uid":1,"r_top_m":1.25,"auto_resize":true}));
    steps.push(json!({
        "step":"auto_resize=true: tank top radius -> sync direct neighbor ctrl0 bottom only",
        "request": {"op":"set_geometry","uid":1,"r_top_m":1.25,"auto_resize":true},
        "ok": r1["ok"], "revision": r1["revision"], "auto_resized_uids": r1["auto_resized_uids"],
        "radii": radii_summary(&r1), "warnings": r1["validation"]["warnings"]
    }));

    let r2 = cs(&mut ed, json!({"id":5,"op":"set_geometry","uid":1,"r_bottom_m":1.3,"auto_resize":false}));
    let mismatch_warnings: Vec<Value> = r2["validation"]["warnings"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter(|w| w.as_str().map(|s| s.contains("interface_radius_mismatch")).unwrap_or(false))
        .collect();
    steps.push(json!({
        "step":"auto_resize=false: only tank changes; direct neighbor unchanged; warning contains uid/end/diff/hint",
        "request": {"op":"set_geometry","uid":1,"r_bottom_m":1.3,"auto_resize":false},
        "ok": r2["ok"], "revision": r2["revision"], "auto_resized_uids": r2["auto_resized_uids"],
        "radii": radii_summary(&r2), "interface_radius_mismatch_warnings": mismatch_warnings
    }));

    let craft_before = r2["craft"].clone();
    let rev_before = r2["revision"].clone();
    let ctrl_h = part(&r2, 0)["height_m"].as_f64().unwrap();
    let r3 = cs(&mut ed, json!({"id":6,"op":"set_geometry","uid":0,"r_bottom_m":0.18,"height_m":ctrl_h + 0.5,"auto_resize":true}));
    let r3_state = cs(&mut ed, json!({"id":7,"op":"get_state"}));
    steps.push(json!({
        "step":"atomic failure: ctrl0 r_bottom=0.18 valid for ctrl0 (min 0.15) but out of tank1 range (min 0.20); coupled height edit rolled back",
        "request": {"op":"set_geometry","uid":0,"r_bottom_m":0.18,"height_m":ctrl_h + 0.5,"auto_resize":true},
        "result": err_summary(&r3), "revision_before": rev_before, "revision_after": r3["revision"],
        "craft_equal_before_after": craft_before == r3_state["craft"],
        "radii_after": radii_summary(&r3_state)
    }));

    let r4 = cs(&mut ed, json!({"id":8,"op":"set_geometry","uid":1,"r_top_m":1.35,"r_bottom_m":1.35,"auto_resize":true}));
    steps.push(json!({
        "step":"mean diameter (rt=rb=1.35): both tank ends sync their respective direct neighbor, one hop each",
        "request": {"op":"set_geometry","uid":1,"r_top_m":1.35,"r_bottom_m":1.35,"auto_resize":true},
        "ok": r4["ok"], "revision": r4["revision"], "auto_resized_uids": r4["auto_resized_uids"],
        "radii": radii_summary(&r4), "warnings": r4["validation"]["warnings"]
    }));

    // Length / extend_end semantics on a separate single-occupied tank.
    let mut ed2 = CraftEditor::new();
    new_ctrl(&mut ed2);
    let s = cs(&mut ed2, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    let h0 = part(&s, 1)["height_m"].as_f64().unwrap();
    let c0 = part(&s, 1)["position_local_m"][1].as_f64().unwrap();
    let top0 = c0 + h0 * 0.5;
    let h1 = h0 + 0.8;
    let ok = cs(&mut ed2, json!({"id":3,"op":"set_geometry","uid":1,"height_m":h1,"extend_end":"bottom"}));
    let c1 = part(&ok, 1)["position_local_m"][1].as_f64().unwrap();
    let rej = cs(&mut ed2, json!({"id":4,"op":"set_geometry","uid":1,"height_m":h1 + 0.5,"extend_end":"top"}));
    steps.push(json!({
        "step":"single occupied tank top: extend_end=bottom moves free bottom, top plane stays fixed; extend_end=top rejected node_occupied",
        "occupied_top_plane_before_m": top0,
        "extend_bottom_ok": ok["ok"], "height_after": part(&ok, 1)["height_m"],
        "center_after_m": c1, "top_plane_after_m": c1 + h1 * 0.5,
        "top_plane_delta_m": (c1 + h1 * 0.5) - top0,
        "extend_top_rejected": err_summary(&rej),
        "revision_preserved_on_reject": rej["revision"] == ok["revision"]
    }));

    let doc = json!({
        "evidence": "v5 set_geometry occupancy/length locks, extend_end, auto_resize one-hop and atomic failure (real outputs)",
        "initial_world_radius_m": R_EARTH,
        "steps": steps
    });
    write_json(dir, "auto_resize.json", &doc);
}

fn gen_free_flight(dir: &PathBuf) {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let _ = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    let _ = cs(&mut ed, json!({"id":3,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    let _ = cs(&mut ed, json!({"id":4,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[6.0,25.0,0.0]}));
    let _ = cs(&mut ed, json!({"id":5,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[-3.0,32.0,0.0]}));
    let r = cs(&mut ed, json!({"id":6,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":4,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let an = r["analysis"].clone();
    let primary_mass = an["total_mass_kg"].as_f64().unwrap();
    let pcom = vec3(&an["com_local_m"]);
    let com1 = vec3(&an["assemblies"][1]["com_local_m"]);
    let com2 = vec3(&an["assemblies"][2]["com_local_m"]);

    let pkg = pkg_from_craft(r["craft"].clone(), "flight");
    let mut sc = pkg["scenario"].clone();
    sc["domains"]["ground"]["collision_model"] = json!("rigid_body");
    sc["domains"]["atmosphere"]["aero_model"] = json!("legacy");
    let scenario: Scenario = serde_json::from_value(sc).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();

    let e = sim.world.state.get(1).unwrap();
    let pos0 = e.frame_pos();
    let att0 = e.body.attitude;
    let exp1 = pos0 + att0.rotate_vec(v4::v4_to_legacy(com1 - pcom));
    let exp2 = pos0 + att0.rotate_vec(v4::v4_to_legacy(com2 - pcom));
    let f1 = e.free_assemblies.iter().find(|f| f.id == 1).unwrap();
    let f2 = e.free_assemblies.iter().find(|f| f.id == 2).unwrap();
    let free_masses = vec![
        json!({"id": 1, "part_uids": [3], "mass_kg": f1.mass_kg, "position_offset_norm_m": (f1.position_frame_m - pos0).norm()}),
        json!({"id": 2, "part_uids": [4, 5], "mass_kg": f2.mass_kg, "position_offset_norm_m": (f2.position_frame_m - pos0).norm()}),
    ];
    let initial_offsets = json!({
        "primary_com_eci_m": pos0.to_array(),
        "craft_local_primary_com_m": pcom.to_array(),
        "craft_local_free1_com_m": com1.to_array(),
        "craft_local_free2_com_m": com2.to_array(),
        "expected_free1_eci_m": exp1.to_array(),
        "actual_free1_eci_m": f1.position_frame_m.to_array(),
        "error_free1_norm_m": (f1.position_frame_m - exp1).norm(),
        "expected_free2_eci_m": exp2.to_array(),
        "actual_free2_eci_m": f2.position_frame_m.to_array(),
        "error_free2_norm_m": (f2.position_frame_m - exp2).norm(),
        "edit_com_distance_free1_m": (com1 - pcom).norm(),
        "world_com_distance_free1_m": (f1.position_frame_m - pos0).norm(),
        "edit_com_distance_free2_m": (com2 - pcom).norm(),
        "world_com_distance_free2_m": (f2.position_frame_m - pos0).norm()
    });

    let d0 = derived(&mut sim, 1);
    let mut throttle_readback = Vec::new();
    for thr in [0.42_f64, 1.0, 0.0, 1.0] {
        sim.execute("test", Command::SendInput { entity: 1, throttle: Some(thr), pitch: None, yaw: None, roll: None }).unwrap();
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        throttle_readback.push(json!({
            "commanded": thr,
            "derived_controls_throttle": d["controls"]["throttle"],
            "state_control_throttle": sim.world.state.get(1).unwrap().control.throttle
        }));
    }
    sim.execute("test", Command::ActivateNextStage { entity: 1 }).unwrap();
    let mut max_main_thrust = 0.0_f64;
    let mut ticks = 0u64;
    let mut saw = [false, false, false, false];
    let mut saw_contact = [false, false];
    let mut saw_damage = [false, false];
    let mut saw_destroy = [false, false];
    let mut saw_explosion = [false, false];
    for _ in 0..240 {
        step(&mut sim, 1);
        ticks += 1;
        let d = derived(&mut sim, 1);
        max_main_thrust = max_main_thrust.max(d["thrust_n"].as_f64().unwrap());
        let evs = events(&mut sim);
        for ev in &evs {
            let data = &ev["data"];
            if data["free_assembly"] != json!(true) {
                continue;
            }
            let aid = data["assembly_id"].as_u64().unwrap_or(0);
            if aid != 1 && aid != 2 {
                continue;
            }
            let i = (aid - 1) as usize;
            match ev["kind"].as_str().unwrap_or("") {
                "GroundContact" => {
                    saw_contact[i] = true;
                    saw[i] = true;
                }
                "PartDamaged" => {
                    saw_damage[i] = true;
                    saw[i] = true;
                }
                "PartDestroyed" => {
                    saw_destroy[i] = true;
                    saw[i] = true;
                }
                "Explosion" => {
                    saw_explosion[i] = true;
                    saw[i] = true;
                }
                _ => {}
            }
        }
        if saw_contact[0] && saw_contact[1] && saw_damage[0] && saw_damage[1] && saw_explosion[0] && saw_explosion[1] {
            break;
        }
    }
    let d_end = derived(&mut sim, 1);
    let all_events = events(&mut sim);
    let free_events: Vec<Value> = all_events
        .iter()
        .filter(|ev| ev["data"]["free_assembly"] == json!(true))
        .cloned()
        .collect();
    let landed_events: Vec<Value> = all_events.iter().filter(|ev| ev["kind"] == "Landed").cloned().collect();
    let e_end = sim.world.state.get(1).unwrap();
    let frozen_before: Vec<Vec3> = e_end.free_assemblies.iter().map(|f| f.position_frame_m).collect();
    let d_mid = derived(&mut sim, 1);
    step(&mut sim, 10);
    let e_after = sim.world.state.get(1).unwrap();
    let frozen_deltas: Vec<Value> = e_after
        .free_assemblies
        .iter()
        .zip(frozen_before.iter())
        .map(|(f, p)| json!({"id": f.id, "alive": f.alive, "position_delta_after_10_ticks_m": (f.position_frame_m - *p).norm()}))
        .collect();
    let mut counts = serde_json::Map::new();
    for k in ["GroundContact", "PartDamaged", "PartDestroyed", "Explosion"] {
        counts.insert(k.to_string(), json!(free_events.iter().filter(|e| e["kind"] == k).count()));
    }

    let doc = json!({
        "evidence": "v5 launch multi-assembly lightweight free bodies: real Simulation run (gravity, ground contact damage/explosion, isolation, throttle readback)",
        "setup": {
            "primary_assembly": {"part_uids": [0,1,2], "description": "ctrl_uncrewed + tank_steel_kerolox + engine_kerolox_liquid"},
            "free_assembly_1": {"part_uids": [3], "description": "single free tank at craft-local [6,25,0]"},
            "free_assembly_2": {"part_uids": [4,5], "description": "free tank+engine subtree at craft-local [-3,32,0]"}
        },
        "analysis": {
            "primary_uid": an["primary_uid"], "total_mass_kg_primary": primary_mass,
            "assemblies": an["assemblies"], "launch_site": an["launch_site"]
        },
        "free_initial_masses_kg": free_masses,
        "initial_offsets": initial_offsets,
        "derived_initial_controls": d0["controls"],
        "derived_initial_launch_site": d0["launch_site"],
        "derived_initial_assemblies": d0["assemblies"],
        "derived_initial_speed_fields": {
            "speed_m_s": d0["speed_m_s"], "vertical_speed_m_s": d0["vertical_speed_m_s"],
            "horizontal_speed_m_s": d0["horizontal_speed_m_s"], "velocity_frame_m_s": d0["velocity_frame_m_s"]
        },
        "throttle_readback": throttle_readback,
        "simulated_ticks": ticks,
        "max_main_thrust_n": max_main_thrust,
        "free_event_counts": counts,
        "free_events": free_events,
        "landed_events": landed_events,
        "main_telemetry_at_end": {
            "part_uids": d_end["parts"].as_array().unwrap().iter().map(|p| p["uid"].clone()).collect::<Vec<_>>(),
            "engine_uids": d_end["engines"].as_array().unwrap().iter().map(|e| e["uid"].clone()).collect::<Vec<_>>(),
            "mass_kg": d_end["mass_kg"], "controls": d_end["controls"], "landed": d_end["landed"]
        },
        "derived_mid_assemblies": d_mid["assemblies"],
        "derived_end_assemblies": d_end["assemblies"],
        "free_frozen_after_10_more_ticks": frozen_deltas,
        "observed_checks": {
            "free_contacts": saw_contact, "free_damaged": saw_damage, "free_destroyed": saw_destroy, "free_exploded": saw_explosion
        },
        "known_limitations": [
            "free assemblies are lightweight independent bodies: gravity translation + minimum-point ground contact only",
            "no free-body rotation, no tumbling/bounce rigid-body dynamics, no assembly-vs-assembly collision",
            "free assemblies never produce thrust, consume propellant, respond to throttle/attitude/stage commands, or receive flight control",
            "when every part of a free assembly is destroyed it is marked alive=false and frozen (position no longer integrated)"
        ]
    });
    write_json(dir, "free_assembly_flight.json", &doc);
}

fn main() {
    let out = PathBuf::from("reports").join("core").join("v5");
    std::fs::create_dir_all(&out).unwrap();
    gen_assemblies_editor(&out);
    gen_auto_resize(&out);
    gen_free_flight(&out);
}