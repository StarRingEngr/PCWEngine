use pcw_core::command::{Command, Query};
use pcw_core::craft_edit::CraftEditor;
use pcw_core::math::Vec3;
use pcw_core::scenario::Scenario;
use pcw_core::{v4, Simulation};
use serde_json::{json, Value};

const R_EARTH: f64 = 6_371_000.0;

fn close(a: f64, b: f64, tol: f64) {
    assert!((a - b).abs() <= tol, "expected {b} ± {tol}, got {a}");
}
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
fn analysis_part<'a>(state: &'a Value, uid: u64) -> &'a Value {
    state["analysis"]["parts"]
        .as_array()
        .unwrap()
        .iter()
        .find(|p| p["uid"] == json!(uid))
        .unwrap()
}
fn new_ctrl(ed: &mut CraftEditor) -> Value {
    let r = cs(ed, json!({"id": 1, "op": "new", "controller": "ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true), "new failed {r}");
    r
}
fn pkg_from_craft(craft: Value, tag: &str) -> Value {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id": 1, "op": "open", "craft": craft}));
    assert_eq!(r["ok"], json!(true), "open craft failed {r}");
    let path = std::env::temp_dir().join(format!("pcw_v5_{tag}_{}.pcwcraft.json", std::process::id()));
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

#[test]
fn v5_geometry_radius_always_editable_and_length_locking() {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id":3,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let base = r.clone();
    assert_eq!(analysis_part(&base, 1)["node_occupancy"], json!({"top":"occupied","bottom":"occupied"}));
    assert_eq!(analysis_part(&base, 1)["geometry_locks"], json!({"top":true,"bottom":true,"height":true}));
    assert_eq!(
        analysis_part(&base, 1)["geometry_editability"],
        json!({"r_top":true,"r_bottom":true,"extend_top":false,"extend_bottom":false,"height":false,"mean_diameter":true})
    );

    // v5: occupied radius edits are always allowed (length is what occupancy locks).
    let rt = cs(&mut ed, json!({"id":4,"op":"set_geometry","uid":1,"r_top_m":1.15,"auto_resize":false}));
    assert_eq!(rt["ok"], json!(true), "occupied top radius must be editable: {rt}");
    assert_eq!(part(&rt, 1)["r_top_m"], json!(1.15));
    assert_eq!(analysis_part(&rt, 1)["r_top_m"], json!(1.15));
    let warns = rt["validation"]["warnings"].as_array().unwrap();
    let w = warns
        .iter()
        .find(|w| w.as_str().map(|s| s.contains("interface_radius_mismatch")).unwrap_or(false) || w["code"] == json!("interface_radius_mismatch"))
        .expect("expected interface_radius_mismatch warning after non-auto radius edit");
    let wtext = w.as_str().or_else(|| w["message"].as_str()).unwrap_or("").to_string();
    assert!(wtext.contains("uid 0") || wtext.contains("uid 1"), "warning missing uid: {wtext}");
    assert!(wtext.contains("auto_resize"), "warning missing auto_resize hint: {wtext}");

    let rb = cs(&mut ed, json!({"id":5,"op":"set_geometry","uid":1,"r_bottom_m":1.25,"auto_resize":false}));
    assert_eq!(rb["ok"], json!(true), "occupied bottom radius must be editable: {rb}");
    assert_eq!(part(&rb, 1)["r_bottom_m"], json!(1.25));
    let rev = rb["revision"].as_u64().unwrap();
    let craft_before = rb["craft"].clone();

    // Both tank ends occupied: height edit rejected; revision/craft unchanged and error names both ends.
    let rej = cs(&mut ed, json!({"id":6,"op":"set_geometry","uid":1,"height_m":4.8}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("node_occupied"));
    assert_eq!(rej["revision"], json!(rev));
    let msg = rej["error"]["message"].as_str().unwrap();
    assert!(msg.contains("top") && msg.contains("bottom") && msg.contains("occupied"), "{msg}");
    assert!(msg.contains("detach") || msg.contains("remove"), "{msg}");
    assert_eq!(cs(&mut ed, json!({"id":7,"op":"get_state"}))["craft"], craft_before);

    // Root controller bottom is occupied by the tank: its radius is editable too.
    let ctrl_before = part(&rb, 0).clone();
    let rb0 = ctrl_before["r_bottom_m"].as_f64().unwrap();
    let cr = cs(&mut ed, json!({"id":8,"op":"set_geometry","uid":0,"r_bottom_m":1.2}));
    assert_eq!(cr["ok"], json!(true), "occupied root bottom radius must be editable: {cr}");
    assert_eq!(part(&cr, 0)["r_bottom_m"], json!(1.2));
    assert_ne!(rb0, 1.2);

    // Both ends free: extend_end selects the moving end and fixes the opposite plane.
    let mut ed2 = CraftEditor::new();
    let s0 = new_ctrl(&mut ed2);
    let h0 = part(&s0, 0)["height_m"].as_f64().unwrap();
    let c0 = part(&s0, 0)["position_local_m"][1].as_f64().unwrap();
    let bottom0 = c0 - h0 * 0.5;
    let top0 = c0 + h0 * 0.5;
    let h1 = h0 + 1.0;
    let s1 = cs(&mut ed2, json!({"id":2,"op":"set_geometry","uid":0,"height_m":h1,"extend_end":"top"}));
    assert_eq!(s1["ok"], json!(true), "{s1}");
    let c1 = part(&s1, 0)["position_local_m"][1].as_f64().unwrap();
    close(c1 - h1 * 0.5, bottom0, 1e-9); // top moved, bottom fixed
    close(c1 + h1 * 0.5, bottom0 + h1, 1e-9);
    let h2 = h0 + 2.0;
    let s2 = cs(&mut ed2, json!({"id":3,"op":"set_geometry","uid":0,"height_m":h2,"extend_end":"bottom"}));
    assert_eq!(s2["ok"], json!(true), "{s2}");
    let c2 = part(&s2, 0)["position_local_m"][1].as_f64().unwrap();
    close(c2 + h2 * 0.5, bottom0 + h1, 1e-9); // bottom moved, current top fixed
    close(c2 - h2 * 0.5, (bottom0 + h1) - h2, 1e-9);
    let _ = top0;
    let bad = cs(&mut ed2, json!({"id":4,"op":"set_geometry","uid":0,"height_m":h0,"extend_end":"middle"}));
    assert_eq!(bad["ok"], json!(false));
    assert_eq!(bad["error"]["code"], json!("invalid_request"));
}

#[test]
fn v5_geometry_single_occupied_end_detach_and_unlock() {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    assert_eq!(analysis_part(&r, 1)["node_occupancy"], json!({"top":"occupied","bottom":"free"}));
    assert_eq!(analysis_part(&r, 1)["geometry_editability"]["extend_bottom"], json!(true));
    assert_eq!(analysis_part(&r, 1)["geometry_editability"]["extend_top"], json!(false));

    // Radius remains editable on the occupied top.
    let rr = cs(&mut ed, json!({"id":3,"op":"set_geometry","uid":1,"r_top_m":1.1}));
    assert_eq!(rr["ok"], json!(true), "{rr}");
    let rev = rr["revision"].as_u64().unwrap();
    let state_before = rr["craft"].clone();

    // Moving/extending the occupied top is rejected with an actionable message.
    let rej = cs(&mut ed, json!({"id":4,"op":"set_geometry","uid":1,"height_m":4.4,"extend_end":"top"}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("node_occupied"));
    assert_eq!(rej["revision"], json!(rev));
    let msg = rej["error"]["message"].as_str().unwrap();
    assert!(msg.contains("top") && msg.contains("occupied") && msg.contains("bottom"), "{msg}");
    assert!(msg.contains("uid 0") || msg.contains("detach") || msg.contains("remove"), "{msg}");
    assert_eq!(cs(&mut ed, json!({"id":5,"op":"get_state"}))["craft"], state_before);

    // Extending the free bottom keeps the occupied top plane fixed.
    let tank0 = part(&rr, 1).clone();
    let h0 = tank0["height_m"].as_f64().unwrap();
    let c0 = tank0["position_local_m"][1].as_f64().unwrap();
    let top_plane = c0 + h0 * 0.5;
    let ctrl_before = part(&rr, 0)["position_local_m"].clone();
    let h1 = h0 + 0.8;
    let ok = cs(&mut ed, json!({"id":6,"op":"set_geometry","uid":1,"height_m":h1,"extend_end":"bottom"}));
    assert_eq!(ok["ok"], json!(true), "{ok}");
    let c1 = part(&ok, 1)["position_local_m"][1].as_f64().unwrap();
    close(c1 + h1 * 0.5, top_plane, 1e-9); // top plane fixed
    close(c1 - h1 * 0.5, top_plane - h1, 1e-9);
    assert_eq!(part(&ok, 0)["position_local_m"], ctrl_before);

    // Attach engine -> tank bottom occupied; height now rejected.
    let eng = cs(&mut ed, json!({"id":7,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(eng["ok"], json!(true), "{eng}");
    assert_eq!(analysis_part(&eng, 1)["node_occupancy"], json!({"top":"occupied","bottom":"occupied"}));
    let rev = eng["revision"].as_u64().unwrap();
    let rej = cs(&mut ed, json!({"id":8,"op":"set_geometry","uid":1,"height_m":h1 + 0.5,"extend_end":"bottom"}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("node_occupied"));
    assert_eq!(rej["revision"], json!(rev));
    let msg = rej["error"]["message"].as_str().unwrap();
    assert!(msg.contains("top") && msg.contains("bottom") && msg.contains("occupied"), "{msg}");
    assert!(msg.contains("child uid 2") && msg.contains("detach"), "{msg}");

    // Detach the engine: tank bottom becomes free; engine keeps its position and becomes a free assembly.
    let eng_pos = part(&eng, 2)["position_local_m"].clone();
    let primary_dry_before = eng["analysis"]["dry_mass_kg"].as_f64().unwrap();
    let det = cs(&mut ed, json!({"id":9,"op":"detach_part","uid":2}));
    assert_eq!(det["ok"], json!(true), "{det}");
    assert_eq!(det["detached"], json!(true));
    assert_eq!(part(&det, 2)["parent"], Value::Null);
    assert_eq!(part(&det, 2)["position_local_m"], eng_pos);
    assert_eq!(analysis_part(&det, 1)["node_occupancy"], json!({"top":"occupied","bottom":"free"}));
    assert_eq!(det["analysis"]["assemblies"].as_array().unwrap().len(), 2);
    assert!(det["analysis"]["dry_mass_kg"].as_f64().unwrap() < primary_dry_before);

    // Once detached the tank bottom is unlocked and can be stretched down again.
    let upd = cs(&mut ed, json!({"id":10,"op":"set_geometry","uid":1,"height_m":h1 + 0.5,"extend_end":"bottom"}));
    assert_eq!(upd["ok"], json!(true), "detached tank bottom should be free: {upd}");
    close(part(&upd, 1)["height_m"].as_f64().unwrap(), h1 + 0.5, 1e-9);

    // Detaching an already parentless part is a successful no-op with unchanged revision.
    let rev = upd["revision"].as_u64().unwrap();
    let noop = cs(&mut ed, json!({"id":11,"op":"detach_part","uid":2}));
    assert_eq!(noop["ok"], json!(true));
    assert_eq!(noop["detached"], json!(false));
    assert_eq!(noop["revision"], json!(rev));
    let msg = noop["message"].as_str().unwrap();
    assert!(msg.contains("no parent"), "{msg}");
}

#[test]
fn v5_auto_resize_one_hop_and_atomic() {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    // A second controller below the tank gives the tank a bottom neighbor too (parent ctrl0 top/bottom).
    let r = cs(&mut ed, json!({"id":3,"op":"add_part","def":"ctrl_uncrewed","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "second ctrl add failed {r}");
    let base = r.clone();
    assert_eq!(part(&base, 2)["parent"], json!(1));
    assert_eq!(part(&base, 2)["attach_node"], json!("top"));
    let ctrl0_top0 = part(&base, 0)["r_top_m"].as_f64().unwrap();
    let ctrl2_bottom0 = part(&base, 2)["r_bottom_m"].as_f64().unwrap();
    let rev = base["revision"].as_u64().unwrap();

    // auto_resize=true: tank top radius syncs only the direct adjacent controller bottom radius (1 hop).
    let a1 = cs(&mut ed, json!({"id":4,"op":"set_geometry","uid":1,"r_top_m":1.25,"auto_resize":true}));
    assert_eq!(a1["ok"], json!(true), "{a1}");
    assert_eq!(part(&a1, 1)["r_top_m"], json!(1.25));
    assert_eq!(part(&a1, 0)["r_bottom_m"], json!(1.25));
    close(part(&a1, 0)["r_top_m"].as_f64().unwrap(), ctrl0_top0, 1e-9);
    assert_eq!(part(&a1, 2)["r_top_m"], json!(1.0));
    close(part(&a1, 2)["r_bottom_m"].as_f64().unwrap(), ctrl2_bottom0, 1e-9);
    assert_eq!(a1["auto_resized_uids"], json!([0]));
    assert_eq!(a1["revision"], json!(rev + 1));

    // auto_resize=false: only tank changes, neighbor unchanged, mismatch warning appears.
    let rev1 = a1["revision"].as_u64().unwrap();
    let a0 = cs(&mut ed, json!({"id":5,"op":"set_geometry","uid":1,"r_bottom_m":1.3,"auto_resize":false}));
    assert_eq!(a0["ok"], json!(true), "{a0}");
    assert_eq!(part(&a0, 1)["r_bottom_m"], json!(1.3));
    assert_eq!(part(&a0, 2)["r_top_m"], json!(1.0)); // unchanged
    assert_eq!(a0["auto_resized_uids"], json!([]));
    assert_eq!(a0["revision"], json!(rev1 + 1));
    let warns = a0["validation"]["warnings"].as_array().unwrap();
    let w = warns
        .iter()
        .filter_map(|w| w.as_str())
        .find(|m| m.contains("interface_radius_mismatch") && m.contains("uid 1") && m.contains("uid 2"))
        .expect("expected mismatch warning for uid 1 bottom / uid 2 top");
    assert!(w.contains("bottom") && w.contains("top"), "{w}");
    assert!(w.contains("auto_resize") && w.contains("0.300"), "{w}");

    // Atomic failure: target radius 0.18 is valid for ctrl0 (min 0.15) but out of tank's range (min 0.20).
    // The coupled height edit must also be rolled back with revision unchanged.
    let craft_before = a0["craft"].clone();
    let rev2 = a0["revision"].as_u64().unwrap();
    let ctrl_h = part(&a0, 0)["height_m"].as_f64().unwrap();
    let rej = cs(&mut ed, json!({"id":6,"op":"set_geometry","uid":0,"r_bottom_m":0.18,"height_m":ctrl_h + 0.5,"auto_resize":true}));
    assert_eq!(rej["ok"], json!(false), "{rej}");
    assert_eq!(rej["error"]["code"], json!("auto_resize_out_of_range"));
    assert_eq!(rej["revision"], json!(rev2));
    let m = rej["error"]["message"].as_str().unwrap();
    assert!(m.contains("uid 1") && m.contains("0.2000"), "{m}");
    let st = cs(&mut ed, json!({"id":7,"op":"get_state"}));
    assert_eq!(st["craft"], craft_before);

    // Mean diameter: both tank endpoints change; both direct neighbors sync, each only at its mating face.
    let a2 = cs(&mut ed, json!({"id":8,"op":"set_geometry","uid":1,"r_top_m":1.35,"r_bottom_m":1.35,"auto_resize":true}));
    assert_eq!(a2["ok"], json!(true), "{a2}");
    assert_eq!(part(&a2, 1)["r_top_m"], json!(1.35));
    assert_eq!(part(&a2, 1)["r_bottom_m"], json!(1.35));
    assert_eq!(part(&a2, 0)["r_bottom_m"], json!(1.35));
    assert_eq!(part(&a2, 2)["r_top_m"], json!(1.35));
    close(part(&a2, 0)["r_top_m"].as_f64().unwrap(), ctrl0_top0, 1e-9);
    close(part(&a2, 2)["r_bottom_m"].as_f64().unwrap(), ctrl2_bottom0, 1e-9);
    assert_eq!(a2["auto_resized_uids"], json!([0, 2]));
}

#[test]
fn v5_free_editing_assemblies_and_remove_semantics() {
    let mut ed = CraftEditor::new();
    let base = new_ctrl(&mut ed);
    assert_eq!(base["analysis"]["primary_uid"], json!(0));
    let assemblies = base["analysis"]["assemblies"].as_array().unwrap();
    assert_eq!(assemblies.len(), 1);
    assert_eq!(assemblies[0]["id"], json!(0));
    assert_eq!(assemblies[0]["part_uids"], json!([0]));
    assert_eq!(assemblies[0]["primary"], json!(true));
    assert_eq!(assemblies[0]["controllable"], json!(true));
    let base_mass = base["analysis"]["total_mass_kg"].as_f64().unwrap();
    let base_dry = base["analysis"]["dry_mass_kg"].as_f64().unwrap();
    let base_com = base["analysis"]["com_local_m"].clone();

    // Free add requires an explicit position.
    let bad = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox"}));
    assert_eq!(bad["ok"], json!(false));
    assert_eq!(bad["error"]["code"], json!("invalid_request"));
    assert!(bad["error"]["message"].as_str().unwrap().contains("position_local_m"), "{bad}");
    let rev0 = bad["revision"].as_u64().unwrap();

    let add = cs(&mut ed, json!({"id":3,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[3.0,-1.0,0.5]}));
    assert_eq!(add["ok"], json!(true), "free tank add failed {add}");
    assert_eq!(add["revision"], json!(rev0 + 1));
    assert_eq!(part(&add, 1)["parent"], Value::Null);
    assert_eq!(part(&add, 1)["parent_node"], Value::Null);
    assert_eq!(part(&add, 1)["attach_node"], Value::Null);
    assert_eq!(part(&add, 1)["position_local_m"], json!([3.0,-1.0,0.5]));
    let a: Vec<&Value> = add["analysis"]["assemblies"].as_array().unwrap().iter().collect();
    assert_eq!(a.len(), 2);
    assert_eq!(a[0]["id"], json!(0));
    assert_eq!(a[0]["part_uids"], json!([0]));
    assert_eq!(a[0]["primary"], json!(true));
    assert_eq!(a[1]["id"], json!(1));
    assert_eq!(a[1]["part_uids"], json!([1]));
    assert_eq!(a[1]["primary"], json!(false));
    assert_eq!(a[1]["has_controller"], json!(false));
    assert_eq!(a[1]["controllable"], json!(false));
    assert!(a[1]["mass_kg"].as_f64().unwrap() > 100.0);
    assert_eq!(analysis_part(&add, 1)["assembly_id"], json!(1));
    assert_eq!(analysis_part(&add, 0)["assembly_id"], json!(0));
    // Primary-only legacy top-level fields are not polluted by the free tank.
    close(add["analysis"]["total_mass_kg"].as_f64().unwrap(), base_mass, 1e-6);
    close(add["analysis"]["dry_mass_kg"].as_f64().unwrap(), base_dry, 1e-6);
    assert_eq!(add["analysis"]["com_local_m"], base_com);
    close(a[0]["mass_kg"].as_f64().unwrap(), base_mass, 1e-6);

    // Attach an engine under the free tank: still a separate free subtree of two parts.
    let add_eng = cs(&mut ed, json!({"id":4,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(add_eng["ok"], json!(true), "{add_eng}");
    assert_eq!(part(&add_eng, 2)["parent"], json!(1));
    let a: Vec<&Value> = add_eng["analysis"]["assemblies"].as_array().unwrap().iter().collect();
    assert_eq!(a.len(), 2);
    assert_eq!(a[1]["part_uids"], json!([1,2]));
    assert_eq!(a[1]["part_count"], json!(2));
    assert_eq!(analysis_part(&add_eng, 2)["assembly_id"], json!(1));
    close(add_eng["analysis"]["total_mass_kg"].as_f64().unwrap(), base_mass, 1e-6);
    let free_mass = a[1]["mass_kg"].as_f64().unwrap();
    let p1 = vec3(&part(&add_eng, 1)["position_local_m"]);
    let p2 = vec3(&part(&add_eng, 2)["position_local_m"]);
    let rel = p2 - p1;

    // Free move of the free tank moves its whole subtree rigidly and preserves the explicit position.
    let mv = cs(&mut ed, json!({"id":5,"op":"move_part","uid":1,"position_local_m":[5.0,0.5,-1.0]}));
    assert_eq!(mv["ok"], json!(true), "{mv}");
    assert_eq!(part(&mv, 1)["parent"], Value::Null);
    assert_eq!(part(&mv, 1)["position_local_m"], json!([5.0,0.5,-1.0]));
    let q1 = vec3(&part(&mv, 1)["position_local_m"]);
    let q2 = vec3(&part(&mv, 2)["position_local_m"]);
    close((q1 - Vec3::new(5.0, 0.5, -1.0)).norm(), 0.0, 1e-9);
    close((q2 - q1 - rel).norm(), 0.0, 1e-6);
    assert_eq!(analysis_part(&mv, 2)["assembly_id"], json!(1));

    // Attach the free subtree root onto the primary controller bottom (snap move) -> one assembly.
    let snap = cs(&mut ed, json!({"id":6,"op":"move_part","uid":1,"attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(snap["ok"], json!(true), "{snap}");
    assert_eq!(part(&snap, 1)["parent"], json!(0));
    assert_eq!(part(&snap, 1)["parent_node"], json!("bottom"));
    let a = snap["analysis"]["assemblies"].as_array().unwrap();
    assert_eq!(a.len(), 1);
    assert_eq!(a[0]["part_uids"], json!([0,1,2]));
    let total_single = a[0]["mass_kg"].as_f64().unwrap();
    close(total_single - base_mass, free_mass, 1e-6);

    // Primary controller cannot be free-moved/detached.
    let cv = cs(&mut ed, json!({"id":7,"op":"move_part","uid":0,"position_local_m":[1.0,1.0,1.0]}));
    assert_eq!(cv["ok"], json!(false));
    assert_eq!(cv["error"]["code"], json!("cannot_move_root"));

    // Detach the engine only: tank stays attached to primary, engine is a free assembly with preserved position.
    let eng_pos = part(&snap, 2)["position_local_m"].clone();
    let det = cs(&mut ed, json!({"id":8,"op":"detach_part","uid":2}));
    assert_eq!(det["ok"], json!(true), "{det}");
    assert_eq!(det["detached"], json!(true));
    assert_eq!(part(&det, 2)["parent"], Value::Null);
    assert_eq!(part(&det, 2)["position_local_m"], eng_pos);
    let a = det["analysis"]["assemblies"].as_array().unwrap();
    assert_eq!(a.len(), 2);
    assert_eq!(a[0]["part_uids"], json!([0,1]));
    assert_eq!(a[1]["part_uids"], json!([2]));

    // Re-attach the engine so the tank has a child again, then default remove deletes only the tank.
    let reattach = cs(&mut ed, json!({"id":9,"op":"move_part","uid":2,"attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(reattach["ok"], json!(true), "{reattach}");
    let eng_pos2 = part(&reattach, 2)["position_local_m"].clone();
    let before_remove = reattach["craft"].clone();
    let rm = cs(&mut ed, json!({"id":10,"op":"remove_part","uid":1}));
    assert_eq!(rm["ok"], json!(true), "default remove failed {rm}");
    let remaining: Vec<u64> = rm["craft"]["parts"].as_array().unwrap().iter().map(|p| p["uid"].as_u64().unwrap()).collect();
    assert_eq!(remaining, vec![0, 2]);
    assert_eq!(part(&rm, 2)["parent"], Value::Null);
    assert_eq!(part(&rm, 2)["parent_node"], Value::Null);
    assert_eq!(part(&rm, 2)["attach_node"], Value::Null);
    assert_eq!(part(&rm, 2)["position_local_m"], eng_pos2);
    // Default remove must not prune retained engine actions from the existing stage plan.
    let plan_kept = rm["craft"]["stage_plan"].as_array().cloned().unwrap_or_default();
    let mut uid2_still_planned = false;
    for st in &plan_kept {
        for act in st["actions"].as_array().cloned().unwrap_or_default() {
            for u in act["parts"].as_array().cloned().unwrap_or_default() {
                if u == json!(2) {
                    uid2_still_planned = true;
                }
            }
        }
    }
    assert!(uid2_still_planned, "default remove must retain surviving engine uid2 in stage_plan: {plan_kept:?}");
    let a = rm["analysis"]["assemblies"].as_array().unwrap();
    assert_eq!(a.len(), 2);
    assert_eq!(a[0]["part_uids"], json!([0]));
    assert_eq!(a[1]["part_uids"], json!([2]));
    assert_eq!(analysis_part(&rm, 2)["assembly_id"], json!(1));

    // Undo restores the deleted tank and its original parent/child connections.
    let un = cs(&mut ed, json!({"id":11,"op":"undo"}));
    assert_eq!(un["ok"], json!(true), "{un}");
    assert_eq!(un["craft"], before_remove);
    assert_eq!(part(&un, 1)["parent"], json!(0));
    assert_eq!(part(&un, 2)["parent"], json!(1));

    // Primary controller cannot be removed, even with cascade=true.
    let rev = un["revision"].as_u64().unwrap();
    for cascade in [false, true] {
        let rej = cs(&mut ed, json!({"id":12,"op":"remove_part","uid":0,"cascade":cascade}));
        assert_eq!(rej["ok"], json!(false));
        assert_eq!(rej["error"]["code"], json!("cannot_remove_root"));
        assert_eq!(rej["revision"], json!(rev));
    }
    assert_eq!(cs(&mut ed, json!({"id":13,"op":"get_state"}))["craft"], un["craft"]);

    // cascade=true removes the selected tank and its engine subtree; stage plan references are pruned.
    let cas = cs(&mut ed, json!({"id":14,"op":"remove_part","uid":1,"cascade":true}));
    assert_eq!(cas["ok"], json!(true), "cascade remove failed {cas}");
    let remaining: Vec<u64> = cas["craft"]["parts"].as_array().unwrap().iter().map(|p| p["uid"].as_u64().unwrap()).collect();
    assert_eq!(remaining, vec![0]);
    let plan = cas["craft"]["stage_plan"].as_array().cloned().unwrap_or_default();
    for st in &plan {
        for act in st["actions"].as_array().cloned().unwrap_or_default() {
            for u in act["parts"].as_array().cloned().unwrap_or_default() {
                assert!(u != json!(1) && u != json!(2), "removed uid left in stage_plan: {cas}");
            }
        }
    }
}

#[test]
fn v5_save_reopen_roundtrip_preserves_multi_root() {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id":3,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[6.0,1.5,-2.0]}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id":4,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":2,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let before = r["craft"].clone();
    let an_before = r["analysis"].clone();
    let path = std::env::temp_dir().join(format!("pcw_v5_roundtrip_{}.pcwcraft.json", std::process::id()));
    let ps = path.to_string_lossy().to_string();
    let sv = cs(&mut ed, json!({"id":5,"op":"save_as","path":ps}));
    assert_eq!(sv["ok"], json!(true), "{sv}");

    let mut ed2 = CraftEditor::new();
    let ro = cs(&mut ed2, json!({"id":1,"op":"open","path":ps}));
    assert_eq!(ro["ok"], json!(true), "{ro}");
    let _ = std::fs::remove_file(&path);
    assert_eq!(ro["craft"]["primary_uid"], json!(0));
    assert_eq!(ro["craft"]["parts"].as_array().unwrap().len(), 4);
    let bp = before["parts"].as_array().unwrap();
    let rp = ro["craft"]["parts"].as_array().unwrap();
    for (a, b) in bp.iter().zip(rp.iter()) {
        for k in ["uid", "def", "parent", "parent_node", "attach_node"] {
            assert_eq!(a[k], b[k], "roundtrip field {k} differs for uid {}: {a} vs {b}", a["uid"]);
        }
        let pa = vec3(&a["position_local_m"]);
        let pb = vec3(&b["position_local_m"]);
        close((pa - pb).norm(), 0.0, 1e-9);
    }
    assert_eq!(ro["analysis"]["assemblies"].as_array().unwrap().len(), 2);
    assert_eq!(ro["analysis"]["assemblies"][0]["part_uids"], an_before["assemblies"][0]["part_uids"]);
    assert_eq!(ro["analysis"]["assemblies"][1]["part_uids"], an_before["assemblies"][1]["part_uids"]);
    close(ro["analysis"]["total_mass_kg"].as_f64().unwrap(), an_before["total_mass_kg"].as_f64().unwrap(), 1e-6);
    close(ro["analysis"]["assemblies"][1]["mass_kg"].as_f64().unwrap(), an_before["assemblies"][1]["mass_kg"].as_f64().unwrap(), 1e-6);
    assert_eq!(analysis_part(&ro, 2)["assembly_id"], json!(1));
    assert_eq!(analysis_part(&ro, 3)["assembly_id"], json!(1));
}

#[test]
fn v5_launch_free_assemblies_fall_damage_and_isolated() {
    let mut ed = CraftEditor::new();
    new_ctrl(&mut ed);
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id":3,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    // Free single tank 25 m above the pad, and a free tank+engine subtree 32 m above.
    let r = cs(&mut ed, json!({"id":4,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[6.0,25.0,0.0]}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id":5,"op":"add_part","def":"tank_steel_kerolox","position_local_m":[-3.0,32.0,0.0]}));
    assert_eq!(r["ok"], json!(true), "{r}");
    let r = cs(&mut ed, json!({"id":6,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":4,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "{r}");
    assert_eq!(r["analysis"]["assemblies"].as_array().unwrap().len(), 3);
    let an = r["analysis"].clone();
    assert_eq!(an["launch_site"], json!({"ground_altitude_m":0.0,"pad_top_altitude_m":0.0,"earth_radius_m":R_EARTH}));
    let primary_mass = an["total_mass_kg"].as_f64().unwrap();
    let pcom = vec3(&an["com_local_m"]);
    let com1 = vec3(&an["assemblies"][1]["com_local_m"]);
    let com2 = vec3(&an["assemblies"][2]["com_local_m"]);
    assert_ne!(com1, pcom);
    assert_ne!(com2, pcom);

    let pkg = pkg_from_craft(r["craft"].clone(), "freeflight");
    let mut sim = sim_from_pkg(pkg, |_sc| {});
    let e = sim.world.state.get(1).unwrap();
    let pos0 = e.frame_pos();
    let att0 = e.body.attitude;
    let free0: Vec<_> = e.free_assemblies.iter().map(|f| (f.id, f.part_uids.clone(), f.mass_kg, f.position_frame_m)).collect();
    assert_eq!(free0.len(), 2);
    // Initial free positions use craft-local COM offsets rotated by the launch attitude.
    let exp1 = pos0 + att0.rotate_vec(v4::v4_to_legacy(com1 - pcom));
    let exp2 = pos0 + att0.rotate_vec(v4::v4_to_legacy(com2 - pcom));
    let f1 = e.free_assemblies.iter().find(|f| f.id == 1).unwrap();
    let f2 = e.free_assemblies.iter().find(|f| f.id == 2).unwrap();
    close((f1.position_frame_m - exp1).norm(), 0.0, 1e-5);
    close((f2.position_frame_m - exp2).norm(), 0.0, 1e-5);
    assert!((f1.position_frame_m - pos0).norm() > 10.0);
    close((f1.position_frame_m - pos0).norm(), (com1 - pcom).norm(), 1e-5);
    assert!(f1.min_altitude_m > 10.0 && f2.min_altitude_m > 10.0, "free assemblies should start above ground: {} {}", f1.min_altitude_m, f2.min_altitude_m);
    // Free assembly masses come from their own parts and never include primaries.
    assert!(f1.mass_kg > 100.0 && f2.mass_kg > f1.mass_kg);
    let sum_free = f1.mass_kg + f2.mass_kg;
    assert!(an["assemblies"][1]["mass_kg"].as_f64().unwrap() > 100.0);
    close(an["assemblies"][1]["mass_kg"].as_f64().unwrap(), f1.mass_kg, 1e-3);
    close(an["assemblies"][2]["mass_kg"].as_f64().unwrap(), f2.mass_kg, 1e-3);

    // Derived exposes both assemblies and primary-only legacy fields.
    let d0 = derived(&mut sim, 1);
    assert_eq!(d0["launch_site"], json!({"ground_altitude_m":0.0,"pad_top_altitude_m":0.0,"earth_radius_m":R_EARTH}));
    close(d0["mass_kg"].as_f64().unwrap(), primary_mass, 1e-3);
    assert!(sum_free > 1000.0);
    let da = d0["assemblies"].as_array().unwrap();
    assert_eq!(da.len(), 3);
    assert_eq!(da[0]["id"], json!(0));
    assert_eq!(da[0]["primary"], json!(true));
    assert_eq!(da[0]["part_uids"], json!([0,1,2]));
    assert_eq!(da[1]["id"], json!(1));
    assert_eq!(da[1]["primary"], json!(false));
    assert_eq!(da[1]["part_uids"], json!([3]));
    assert_eq!(da[2]["id"], json!(2));
    assert_eq!(da[2]["part_uids"], json!([4,5]));
    assert!(da[1]["min_altitude_m"].as_f64().unwrap() > 10.0);
    assert!(da[2]["min_altitude_m"].as_f64().unwrap() > 10.0);
    assert_eq!(d0["parts"].as_array().unwrap().len(), 3); // only primary parts in legacy list
    assert_eq!(d0["engines"].as_array().unwrap().len(), 1);

    // Explicit throttle commands read back from core state (controls.throttle).
    close(d0["controls"]["throttle"].as_f64().unwrap(), 0.0, 1e-9);
    for (thr, id) in [(0.42, 10), (1.0, 11), (0.0, 12), (1.0, 13)] {
        sim.execute("test", Command::SendInput { entity: 1, throttle: Some(thr), pitch: None, yaw: None, roll: None }).unwrap();
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        close(d["controls"]["throttle"].as_f64().unwrap(), thr, 1e-9);
        close(sim.world.state.get(1).unwrap().control.throttle, thr, 1e-9);
        let _ = id;
    }
    sim.execute("test", Command::ActivateNextStage { entity: 1 }).unwrap();
    let mut saw_free_contact = [false, false];
    let mut saw_damage = [false, false];
    let mut saw_explosion = [false, false];
    let mut saw_destroy = [false, false];
    let mut max_main_thrust = 0.0_f64;
    for _ in 0..240 {
        step(&mut sim, 1);
        let d = derived(&mut sim, 1);
        max_main_thrust = max_main_thrust.max(d["thrust_n"].as_f64().unwrap());
        // Free assemblies never respond to main throttle / stage: their radial velocity stays non-positive
        // before ground contact and they have no thrust of their own.
        let e = sim.world.state.get(1).unwrap();
        for f in &e.free_assemblies {
            if f.alive && !f.on_ground {
                let radial = f.position_frame_m.normalized();
                let vr = f.velocity_frame_m_s.dot(radial);
                assert!(vr <= 1e-6, "free assembly {} gained upward velocity from main throttle/attitude: {vr}", f.id);
            }
        }
        if saw_free_contact[0] && saw_free_contact[1] && saw_damage[0] && saw_damage[1] && saw_explosion[0] && saw_explosion[1] {
            break;
        }
        let evs = events(&mut sim);
        for ev in &evs {
            let data = &ev["data"];
            if data["free_assembly"] != json!(true) {
                continue;
            }
            let aid = data["assembly_id"].as_u64().unwrap_or(0);
            if aid != 1 && aid != 2 { continue; }
            let i = (aid - 1) as usize;
            match ev["kind"].as_str().unwrap_or("") {
                "GroundContact" => {
                    saw_free_contact[i] = true;
                    assert!(data["impact_speed_m_s"].as_f64().unwrap() > 1.0, "free contact impact too low: {ev}");
                    assert!(data["position_frame_m"].as_array().unwrap().len() == 3);
                    let radial_pos = vec3(&data["position_frame_m"]).norm();
                    assert!(radial_pos >= R_EARTH - 1e-2, "free assembly penetrated ground: {radial_pos}");
                }
                "PartDamaged" => saw_damage[i] = true,
                "PartDestroyed" => saw_destroy[i] = true,
                "Explosion" => {
                    saw_explosion[i] = true;
                    assert!(data["energy_j"].as_f64().unwrap() > 0.0);
                    assert!(data["radius_m"].as_f64().unwrap() > 0.0);
                }
                _ => {}
            }
        }
        if saw_free_contact[0] && saw_free_contact[1] && saw_damage[0] && saw_damage[1] && saw_explosion[0] && saw_explosion[1] {
            break;
        }
    }
    assert!(max_main_thrust > 1000.0, "main engine should be producing thrust during the drop: {max_main_thrust}");
    assert!(saw_free_contact[0] && saw_free_contact[1], "free assemblies must emit GroundContact: {:?} {:?}", saw_free_contact, saw_free_contact);
    assert!(saw_damage[0] && saw_damage[1], "free assemblies must emit PartDamaged: {:?}", saw_damage);
    assert!(saw_destroy[0] && saw_destroy[1], "free assemblies must emit PartDestroyed: {:?}", saw_destroy);
    assert!(saw_explosion[0] && saw_explosion[1], "free assemblies must emit Explosion: {:?}", saw_explosion);

    // Free assemblies stay out of the primary Derived parts/engines, and impact does not make the main craft "landed".
    let d_end = derived(&mut sim, 1);
    let primary_uids: Vec<u64> = d_end["parts"].as_array().unwrap().iter().map(|p| p["uid"].as_u64().unwrap()).collect();
    assert_eq!(primary_uids, vec![0, 1, 2]);
    let eng_uids: Vec<u64> = d_end["engines"].as_array().unwrap().iter().map(|e| e["uid"].as_u64().unwrap()).collect();
    assert_eq!(eng_uids, vec![2]);
    let evs = events(&mut sim);
    // Landed events, if any, must only belong to entity 1's own ground contact, never carry a free assembly id.
    for ev in &evs {
        if ev["kind"] == "Landed" {
            assert!(ev["entity"] != json!(1) || ev["data"]["assembly_id"].is_null(), "free assembly landing leaked into primary Landed: {ev}");
        }
    }
    // Free assemblies are on the ground and all parts destroyed -> alive=false, mass 0, frozen.
    let e = sim.world.state.get(1).unwrap();
    for f in &e.free_assemblies {
        assert!(!f.alive, "free assembly {} should be fully destroyed", f.id);
        assert_eq!(f.mass_kg, 0.0);
        assert!(f.min_altitude_m >= -1e-2, "free assembly {} below ground: {}", f.id, f.min_altitude_m);
    }
    let frozen: Vec<Vec3> = e.free_assemblies.iter().map(|f| f.position_frame_m).collect();
    let dmid = derived(&mut sim, 1);
    let da = dmid["assemblies"].as_array().unwrap();
    assert_eq!(da[1]["alive"], json!(false));
    assert_eq!(da[2]["alive"], json!(false));
    step(&mut sim, 10);
    let e = sim.world.state.get(1).unwrap();
    for (f, p) in e.free_assemblies.iter().zip(frozen.iter()) {
        assert!((f.position_frame_m - *p).norm() < 1e-9, "dead free assembly {} must not keep integrating", f.id);
    }
}

#[test]
fn v5_catalog_properties_schema_and_color_edit() {
    let mut ed = CraftEditor::new();
    let cat = cs(&mut ed, json!({"id":1,"op":"catalog"}));
    assert_eq!(cat["ok"], json!(true));
    let parts = cat["catalog"]["parts"].as_array().unwrap();
    let getp = |id: &str| parts.iter().find(|p| p["id"] == id).unwrap_or_else(|| panic!("missing def {id}"));
    let by_key = |def: &Value, key: &str| -> Value {
        def["properties"]
            .as_array()
            .unwrap_or_else(|| panic!("def {} missing properties array: {def}", def["id"]))
            .iter()
            .find(|p| p["key"] == key)
            .unwrap_or_else(|| panic!("def {} missing property {key}", def["id"]))
            .clone()
    };
    let check_common = |def: &Value| {
        let props = def["properties"].as_array().unwrap_or_else(|| panic!("{} missing properties: {def}", def["id"]));
        assert!(!props.is_empty());
        let mut keys = std::collections::BTreeSet::new();
        for p in props {
            for k in ["key","label","group","type","unit","min","max","step","editable","affects_physics","submit"] {
                assert!(p.get(k).is_some(), "{} property {:?} missing {k}: {p}", def["id"], p["key"]);
            }
            assert!(p["type"].is_string(), "{} property {:?} type must be string: {p}", def["id"], p["key"]);
            assert!((p["editable"] == json!(true)) || (p["editable"] == json!(false)));
            let sub = p["submit"].as_str().unwrap();
            if p["editable"] == json!(false) {
                assert_eq!(sub, "read_only", "{} property {:?} read-only submit", def["id"], p["key"]);
            } else {
                assert!(sub == "set_geometry" || sub == "set_property", "{} property {:?} editable submit={sub}", def["id"], p["key"]);
            }
            assert!(keys.insert(p["key"].as_str().unwrap().to_string()), "duplicate property key {}", p["key"]);
        }
    };
    let ctrl = getp("ctrl_uncrewed");
    let tank = getp("tank_steel_kerolox");
    let engine = getp("engine_kerolox_liquid");
    check_common(ctrl);
    check_common(tank);
    check_common(engine);

    for k in ["r_top_m", "r_bottom_m", "height_m"] {
        let f = by_key(ctrl, k);
        assert_eq!(f["editable"], json!(true));
        assert_eq!(f["submit"], json!("set_geometry"));
        assert_eq!(f["affects_physics"], json!(true));
        assert!(f["min"].as_f64().unwrap() < f["max"].as_f64().unwrap());
        assert!(f["step"].as_f64().unwrap() > 0.0);
        let f = by_key(tank, k);
        assert_eq!(f["editable"], json!(true));
        assert_eq!(f["submit"], json!("set_geometry"));
        assert_eq!(f["affects_physics"], json!(true));
    }
    let col = by_key(ctrl, "color");
    assert_eq!(col["editable"], json!(true));
    assert_eq!(col["affects_physics"], json!(false));
    assert_eq!(col["submit"], json!("set_property"));
    assert_eq!(col["type"], json!("string"));
    let dry = by_key(ctrl, "dry_mass_kg");
    assert_eq!(dry["editable"], json!(false));
    assert_eq!(dry["submit"], json!("read_only"));
    let col = by_key(tank, "color");
    assert_eq!(col["editable"], json!(true));
    assert_eq!(col["affects_physics"], json!(false));
    assert_eq!(col["submit"], json!("set_property"));
    let fill = by_key(tank, "fill");
    assert_eq!(fill["editable"], json!(true));
    assert_eq!(fill["affects_physics"], json!(true));
    assert_eq!(fill["submit"], json!("set_property"));
    close(fill["min"].as_f64().unwrap(), 0.0, 1e-12);
    close(fill["max"].as_f64().unwrap(), 1.0, 1e-12);
    for k in ["capacity_kg", "dry_mass_kg", "propellant_density_kg_m3"] {
        let f = by_key(tank, k);
        assert_eq!(f["editable"], json!(false), "{k}");
        assert_eq!(f["submit"], json!("read_only"), "{k}");
    }
    for k in ["max_gimbal_deg", "nozzle_length_m", "gimbal_rate_deg_s", "min_throttle"] {
        let f = by_key(engine, k);
        assert_eq!(f["editable"], json!(true), "{k}");
        assert_eq!(f["submit"], json!("set_property"), "{k}");
        assert_eq!(f["affects_physics"], json!(true), "{k}");
    }
    let col = by_key(engine, "color");
    assert_eq!(col["editable"], json!(true));
    assert_eq!(col["affects_physics"], json!(false));
    assert_eq!(col["submit"], json!("set_property"));
    for k in ["nozzle_exit_radius_m", "vacuum_thrust_n", "vacuum_isp_s", "base_height_m", "pivot_offset_m", "height_m", "dry_mass_kg"] {
        let f = by_key(engine, k);
        assert_eq!(f["editable"], json!(false), "{k}");
        assert_eq!(f["submit"], json!("read_only"), "{k}");
    }

    // color is a real editable cosmetic property: set_property validates, reads back, and leaves mass/geometry unchanged.
    let _ = new_ctrl(&mut ed);
    let s = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    let _ = s;
    let before = cs(&mut ed, json!({"id":3,"op":"get_state"}));
    let mass0 = before["analysis"]["total_mass_kg"].as_f64().unwrap();
    let geom0 = part(&before, 1)["height_m"].clone();
    let col_edit = cs(&mut ed, json!({"id":4,"op":"set_property","uid":1,"key":"color","value":"#ff5500"}));
    assert_eq!(col_edit["ok"], json!(true), "{col_edit}");
    assert_eq!(part(&col_edit, 1)["color"], json!("#ff5500"));
    assert_eq!(analysis_part(&col_edit, 1)["color"], json!("#ff5500"));
    close(col_edit["analysis"]["total_mass_kg"].as_f64().unwrap(), mass0, 1e-9);
    assert_eq!(part(&col_edit, 1)["height_m"], geom0);
    let bad = cs(&mut ed, json!({"id":5,"op":"set_property","uid":1,"key":"color","value":123}));
    assert_eq!(bad["ok"], json!(false));
    assert_eq!(bad["error"]["code"], json!("invalid_value"));
    // Geometry properties (submit=set_geometry) cannot bypass set_geometry range/occupancy rules through set_property.
    let rev_bad = bad["revision"].as_u64().unwrap();
    let bad = cs(&mut ed, json!({"id":6,"op":"set_property","uid":1,"key":"r_top_m","value":1.2}));
    assert_eq!(bad["ok"], json!(false));
    assert_eq!(bad["error"]["code"], json!("property_not_editable"));
    assert_eq!(bad["revision"], json!(rev_bad));
    assert_eq!(part(&cs(&mut ed, json!({"id":7,"op":"get_state"})), 1)["r_top_m"], json!(1.0));
}