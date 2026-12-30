use pcw_core::command::{Command, Query};
use pcw_core::craft_edit::CraftEditor;
use pcw_core::math::{Vec3};
use pcw_core::scenario::Scenario;
use pcw_core::{v4, Simulation};
use serde_json::{json, Value};

const R_EARTH: f64 = 6_371_000.0;
fn close(a: f64, b: f64, tol: f64) { assert!((a - b).abs() <= tol, "expected {b} ± {tol}, got {a}"); }
fn cs(ed: &mut CraftEditor, req: Value) -> Value { ed.handle_request(req) }
fn step(sim: &mut Simulation, ticks: u64) { sim.execute("test", Command::Step { ticks }).unwrap(); }
fn derived(sim: &mut Simulation, e: u32) -> Value { sim.query("test", Query::Derived { entity: e }).unwrap() }
fn events(sim: &mut Simulation) -> Vec<Value> {
    sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap()["events"].as_array().cloned().unwrap_or_default()
}
fn vec3(v: &Value) -> Vec3 {
    let a = v.as_array().unwrap();
    Vec3::new(a[0].as_f64().unwrap(), a[1].as_f64().unwrap(), a[2].as_f64().unwrap())
}
fn build_mvp(fill: Option<f64>) -> Value {
    let mut ed = CraftEditor::new();
    assert_eq!(cs(&mut ed, json!({"id":1,"op":"new","controller":"ctrl_uncrewed"}))["ok"], json!(true));
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "add tank failed {r}");
    let r = cs(&mut ed, json!({"id":3,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "add engine failed {r}");
    if let Some(f) = fill {
        let r = cs(&mut ed, json!({"id":4,"op":"set_property","uid":1,"key":"fill","value":f}));
        assert_eq!(r["ok"], json!(true), "fill failed {r}");
    }
    cs(&mut ed, json!({"id":5,"op":"get_state"}))
}
fn pkg_from_craft(craft: Value, tag: &str) -> Value {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id":1,"op":"open","craft":craft}));
    assert_eq!(r["ok"], json!(true), "open craft failed {r}");
    let path = std::env::temp_dir().join(format!("pcw_v4_{tag}_{}.pcwcraft.json", std::process::id()));
    let ps = path.to_string_lossy().to_string();
    let r = cs(&mut ed, json!({"id":2,"op":"save_as","path":ps}));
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
fn contact_radius(sc: &Value) -> f64 {
    sc["entities"][0]["tags"]["contact_radius"].as_str().unwrap_or("0").parse().unwrap()
}

#[test]
fn v4_frustum_and_catalog_formulas() {
    let v = v4::frustum_volume(1.2, 0.8, 3.0);
    close(v, std::f64::consts::PI * 3.0 / 3.0 * (1.44 + 0.96 + 0.64), 1e-9);
    let tp = v4::tank_props(1.0, 1.0, 3.5);
    close(tp.wall_t_m, 0.0025, 1e-12);
    let expect_dry = 7850.0 * (2.0 * std::f64::consts::PI * 3.5 * 0.0025 + 2.0 * std::f64::consts::PI * 0.0025 * 1.5) * 1.1;
    close(tp.dry_mass_kg, expect_dry, 1e-6);
    assert!(tp.capacity_kg > 10000.0 && tp.capacity_kg < 12000.0);
    let cp = v4::tank_props(3.0, 3.0, 3.0);
    assert!(cp.wall_t_m > 0.0025 && cp.wall_t_m < 0.01, "pressure wall thickness {}", cp.wall_t_m);
    let c0 = v4::ctrl_dry_mass(1.0, 1.0, 2.9);
    let c1 = v4::ctrl_dry_mass(2.0, 2.0, 2.9);
    assert!(c1 > c0 * 1.5 && c0 > 45.0, "ctrl mass {c0} {c1}");
    let eta_short = v4::engine_divergence_eta(0.78, 0.55, 21.006944);
    let eta_long = v4::engine_divergence_eta(1.8, 0.55, 21.006944);
    assert!(eta_long > eta_short && eta_long < 1.0 && eta_short > 0.8);
    let m_short = v4::engine_nozzle_mass(0.78, 0.55);
    let m_long = v4::engine_nozzle_mass(1.8, 0.55);
    close(m_short, 180.0, 1e-9);
    assert!(m_long > m_short * 2.0);

    let cat = cs(&mut CraftEditor::new(), json!({"id":1,"op":"catalog"}));
    assert_eq!(cat["ok"], json!(true));
    let parts = cat["catalog"]["parts"].as_array().unwrap();
    let getp = |id: &str| parts.iter().find(|p| p["id"] == id).unwrap();
    let ctrl = getp("ctrl_uncrewed");
    assert_eq!(ctrl["mvp_visible"], json!(true));
    assert_eq!(ctrl["kind"], json!("controller"));
    assert_eq!(ctrl["shape"]["r_bottom_m"], json!(1.0));
    assert_eq!(ctrl["shape"]["height_m"], json!(2.9));
    assert_eq!(ctrl["shape"]["editable"], json!(true));
    let tank = getp("tank_steel_kerolox");
    assert_eq!(tank["shape"]["height_m"], json!(3.5));
    assert_eq!(tank["shape"]["height_min_m"], json!(0.4));
    let eng = getp("engine_kerolox_liquid");
    assert_eq!(eng["shape"]["editable"], json!(false));
    assert_eq!(eng["base_height_m"], json!(0.75));
    assert_eq!(eng["pivot_offset_m"], json!(0.75));
    assert_eq!(eng["nozzle_exit_radius_m"], json!(0.55));
    let schema = eng["property_schema"].as_array().unwrap();
    assert!(schema.iter().any(|s| s["key"] == "max_gimbal_deg" && s["editable"] == json!(true) && s["min"] == json!(0.0) && s["max"] == json!(15.0)));
    assert!(schema.iter().any(|s| s["key"] == "nozzle_length_m" && s["editable"] == json!(true) && s["min"] == json!(0.3) && s["max"] == json!(2.0)));
    // Catalog nodes are exposed in v4 craft-local coordinates with axial kinds.
    let nodes = ctrl["attachment_nodes"].as_array().unwrap();
    let top = nodes.iter().find(|n| n["id"] == "top").unwrap();
    assert_eq!(top["kind"], json!("axial"));
    close(top["local_position_m"][1].as_f64().unwrap(), 1.45, 1e-9);
    close(top["normal"][1].as_f64().unwrap(), 1.0, 1e-9);
    // Legacy parts remain present with mvp_visible=false.
    assert!(parts.iter().any(|p| p["id"] == "capsule_mk2" && p["mvp_visible"] == json!(false)));
    assert!(parts.iter().any(|p| p["id"] == "fuel_tank_medium" && p["mvp_visible"] == json!(false)));
}

#[test]
fn v4_craft_serve_workflow_geometry_properties_and_parity() {
    let mut ed = CraftEditor::new();
    let r = cs(&mut ed, json!({"id":1,"op":"new","controller":"ctrl_uncrewed"}));
    assert_eq!(r["ok"], json!(true));
    assert_eq!(r["revision"], json!(1));
    assert_eq!(r["craft"]["parts"][0]["def"], json!("ctrl_uncrewed"));
    assert_eq!(r["craft"]["parts"][0]["position_local_m"], json!([0.0, 0.0, 0.0]));
    let r = cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","geometry":{"r_bottom_m":1.3,"r_top_m":0.8,"height_m":4.0},"attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(r["ok"], json!(true), "tank geometry add failed {r}");
    // Radius mismatch 1.0 parent vs 0.8 child is allowed and produces a warning.
    assert!(r["validation"]["warnings"].as_array().unwrap().iter().any(|w| w.as_str().unwrap_or("").contains("interface_radius_mismatch")), "{r}");
    assert_eq!(r["craft"]["parts"][1]["r_bottom_m"], json!(1.3));
    assert_eq!(r["craft"]["parts"][1]["r_top_m"], json!(0.8));
    assert_eq!(r["craft"]["parts"][1]["height_m"], json!(4.0));
    let expected_ty = 0.0 - 2.9 / 2.0 - 4.0 / 2.0;
    close(r["craft"]["parts"][1]["position_local_m"][1].as_f64().unwrap(), expected_ty, 1e-9);
    let rev = r["revision"].as_u64().unwrap();
    // Out of range geometry rejected without changing revision/state.
    let bad = cs(&mut ed, json!({"id":3,"op":"set_geometry","uid":1,"r_top_m":99.0}));
    assert_eq!(bad["error"]["code"], json!("invalid_geometry"));
    assert_eq!(bad["revision"], json!(rev));
    assert_eq!(cs(&mut ed, json!({"id":4,"op":"get_state"}))["craft"]["parts"][1]["r_top_m"], json!(0.8));

    // U5: adjust the tank while its bottom end is still free (top is occupied by the controller).
    // The occupied top plane stays fixed; bottom radius and height extend downward.
    let g = cs(&mut ed, json!({"id":5,"op":"set_geometry","uid":1,"r_bottom_m":1.2,"height_m":5.0}));
    assert_eq!(g["ok"], json!(true), "set geometry failed {g}");
    let tank_g = &g["craft"]["parts"][1];
    assert_eq!(tank_g["r_bottom_m"], json!(1.2));
    assert_eq!(tank_g["height_m"], json!(5.0));
    let tank_center_y = -2.9 / 2.0 - 5.0 / 2.0;
    close(tank_g["position_local_m"][1].as_f64().unwrap(), tank_center_y, 1e-9);
    // Controller bottom plane (y=-1.45) remains the tank top plane after reflow.
    close(tank_g["position_local_m"][1].as_f64().unwrap() + 5.0 / 2.0, -2.9 / 2.0, 1e-9);
    let tank_props = v4::tank_props(1.2, 0.8, 5.0);
    close(g["analysis"]["parts"][1]["dry_mass_kg"].as_f64().unwrap(), tank_props.dry_mass_kg, 1e-6);
    close(g["analysis"]["parts"][1]["propellant_capacity_kg"].as_f64().unwrap(), tank_props.capacity_kg, 1e-6);
    assert_eq!(g["analysis"]["parts"][1]["node_occupancy"]["top"], json!("occupied"));
    assert_eq!(g["analysis"]["parts"][1]["node_occupancy"]["bottom"], json!("free"));
    assert_eq!(g["analysis"]["parts"][1]["geometry_locks"]["top"], json!(true));
    assert_eq!(g["analysis"]["parts"][1]["geometry_locks"]["bottom"], json!(false));
    assert_eq!(g["analysis"]["parts"][1]["geometry_locks"]["height"], json!(false));

    // Attach engine after the tank edit, so the tank is never resized while both ends are occupied.
    let eng_added = cs(&mut ed, json!({"id":6,"op":"add_part","def":"engine_kerolox_liquid","property_overrides":{"nozzle_length_m":1.1,"max_gimbal_deg":10},"attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(eng_added["ok"], json!(true), "engine add failed {eng_added}");
    let rev = eng_added["revision"].as_u64().unwrap();
    let eng_part = &eng_added["craft"]["parts"][2];
    assert_eq!(eng_part["nozzle_length_m"], json!(1.1));
    close(eng_part["max_gimbal_deg"].as_f64().unwrap(), 10.0, 1e-9);
    close(eng_part["height_m"].as_f64().unwrap(), 0.75 + 1.1, 1e-9);
    let engine_y = tank_center_y - 5.0 / 2.0 - (0.75 + 1.1) / 2.0;
    close(eng_added["craft"]["parts"][2]["position_local_m"][1].as_f64().unwrap(), engine_y, 1e-9);
    let eng_an = eng_added["analysis"]["parts"].as_array().unwrap().iter().find(|p| p["uid"] == 2).unwrap();
    let geom = &eng_an["engine_geometry"];
    close(geom["nozzle_length_m"].as_f64().unwrap(), 1.1, 1e-9);
    let eh = 0.75 + 1.1;
    close(geom["pivot_local_m"][1].as_f64().unwrap(), eh / 2.0 - 0.75, 1e-9);
    close(geom["nozzle_exit_static_local_m"][1].as_f64().unwrap(), eh / 2.0 - 0.75 - 1.1, 1e-9);
    close(geom["divergence_efficiency"].as_f64().unwrap(), v4::engine_divergence_eta(1.1, 0.55, 21.006944), 1e-9);
    assert!(eng_added["analysis"]["total_mass_kg"].as_f64().unwrap() > 0.0);
    assert!(eng_added["analysis"]["com_local_m"][1].as_f64().unwrap() < -2.0);
    assert_eq!(eng_added["analysis"]["coordinate_system"], json!("craft_local"));
    assert_eq!(eng_added["craft"]["connections"][0]["kind"], json!("stack"));
    // With both tank ends connected, geometry locks flag height and both axial nodes.
    assert_eq!(eng_added["analysis"]["parts"][1]["node_occupancy"]["top"], json!("occupied"));
    assert_eq!(eng_added["analysis"]["parts"][1]["node_occupancy"]["bottom"], json!("occupied"));
    assert_eq!(eng_added["analysis"]["parts"][1]["geometry_locks"]["height"], json!(true));

    // Engine geometry is not parametric.
    let rej = cs(&mut ed, json!({"id":7,"op":"set_geometry","uid":2,"r_bottom_m":0.7}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("not_parametric"));
    assert_eq!(rej["revision"], json!(rev));
    // Occupied tank bottom rejects height changes (v5: radius is always editable, length is locked) and preserves revision/state.
    let rej = cs(&mut ed, json!({"id":8,"op":"set_geometry","uid":1,"height_m":4.5}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("node_occupied"));
    assert_eq!(rej["revision"], json!(rev));

    // Editable engine properties synchronize the analysis.
    let p = cs(&mut ed, json!({"id":9,"op":"set_property","uid":2,"key":"nozzle_length_m","value":0.78}));
    assert_eq!(p["ok"], json!(true));
    let dry_long = eng_added["analysis"]["dry_mass_kg"].as_f64().unwrap();
    assert!(p["analysis"]["dry_mass_kg"].as_f64().unwrap() < dry_long);
    let p = cs(&mut ed, json!({"id":10,"op":"set_property","uid":2,"key":"max_gimbal_deg","value":12.0}));
    assert_eq!(p["ok"], json!(true));
    close(p["craft"]["parts"][2]["max_gimbal_deg"].as_f64().unwrap(), 12.0, 1e-9);
    let bad = cs(&mut ed, json!({"id":11,"op":"set_property","uid":2,"key":"max_gimbal_deg","value":20.0}));
    assert_eq!(bad["error"]["code"], json!("invalid_value"));
    let p = cs(&mut ed, json!({"id":12,"op":"set_property","uid":1,"key":"fill","value":0.5}));
    assert_eq!(p["ok"], json!(true));
    close(p["analysis"]["propellant_kg"].as_f64().unwrap(), tank_props.capacity_kg * 0.5, 1e-6);

    // Undo / redo and save / reopen parity.
    let u = cs(&mut ed, json!({"id":13,"op":"undo"}));
    assert_eq!(u["ok"], json!(true));
    let re = cs(&mut ed, json!({"id":14,"op":"redo"}));
    assert_eq!(re["craft"], p["craft"]);
    let path = std::env::temp_dir().join(format!("pcw_v4_workflow_{}.pcwcraft.json", std::process::id()));
    let ps = path.to_string_lossy().to_string();
    let sv = cs(&mut ed, json!({"id":15,"op":"save_as","path":ps}));
    assert_eq!(sv["ok"], json!(true));
    let pkg: Value = serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
    let mut ed2 = CraftEditor::new();
    let ro = cs(&mut ed2, json!({"id":16,"op":"open","path":ps}));
    assert_eq!(ro["ok"], json!(true));
    assert_eq!(ro["analysis"], re["analysis"]);
    let scenario: Scenario = serde_json::from_value(pkg["scenario"].clone()).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();
    let runtime = sim.query("test", Query::CraftAnalysis { entity: 1 }).unwrap();
    assert_eq!(runtime, ro["analysis"]);
    let _ = std::fs::remove_file(&path);

    // Legacy package still opens with old parts mvp_visible=false.
    let mut ed3 = CraftEditor::new();
    let legacy = cs(&mut ed3, json!({"id":16,"op":"open","path": concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures/crafts/new.pcwcraft.json")}));
    assert_eq!(legacy["ok"], json!(true));
    assert!(legacy["craft"]["parts"].as_array().unwrap().iter().all(|p| p["mvp_visible"] == json!(false)));
}

#[test]
fn v4_u5_geometry_occupancy_locks_and_edit_rules() {
    let mut ed = CraftEditor::new();
    let new = cs(&mut ed, json!({"id":1,"op":"new","controller":"ctrl_uncrewed"}));
    assert_eq!(new["ok"], json!(true));
    let ctrl0 = &new["craft"]["parts"][0];
    let h0 = ctrl0["height_m"].as_f64().unwrap();
    let c0 = ctrl0["position_local_m"][1].as_f64().unwrap();
    let bottom_plane0 = c0 - h0 * 0.5;
    assert_eq!(new["analysis"]["parts"][0]["node_occupancy"], json!({"top":"free","bottom":"free"}));
    assert_eq!(new["analysis"]["parts"][0]["geometry_locks"], json!({"top":false,"bottom":false,"height":false}));

    // Both ends free: top radius is editable; height stretches from the fixed bottom plane.
    let stretched = cs(&mut ed, json!({"id":2,"op":"set_geometry","uid":0,"r_top_m":1.1,"height_m":h0 + 1.0}));
    assert_eq!(stretched["ok"], json!(true), "both-free root stretch failed {stretched}");
    let ctrl1 = &stretched["craft"]["parts"][0];
    assert_eq!(ctrl1["r_top_m"], json!(1.1));
    let h1 = ctrl1["height_m"].as_f64().unwrap();
    close(h1, h0 + 1.0, 1e-9);
    close(ctrl1["position_local_m"][1].as_f64().unwrap(), bottom_plane0 + h1 * 0.5, 1e-9);
    close(ctrl1["position_local_m"][1].as_f64().unwrap() - h1 * 0.5, bottom_plane0, 1e-9);
    // CraftAnalysis exposes the same craft-local frame as craft.parts[].
    close(stretched["analysis"]["parts"][0]["position_local_m"][1].as_f64().unwrap(),
          bottom_plane0 + h1 * 0.5, 1e-9);

    let tank_added = cs(&mut ed, json!({"id":3,"op":"add_part","def":"tank_steel_kerolox","geometry":{"r_bottom_m":1.3,"r_top_m":1.0,"height_m":4.0},"attach_to":{"uid":0,"node":"bottom"}}));
    assert_eq!(tank_added["ok"], json!(true), "tank add failed {tank_added}");
    let eng_added = cs(&mut ed, json!({"id":4,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    assert_eq!(eng_added["ok"], json!(true), "engine add failed {eng_added}");
    let rev = eng_added["revision"].as_u64().unwrap();

    // Occupancy/lock contract mirrors connections for all three MVP parts.
    assert_eq!(eng_added["analysis"]["parts"][0]["node_occupancy"], json!({"top":"free","bottom":"occupied"}));
    assert_eq!(eng_added["analysis"]["parts"][0]["geometry_locks"], json!({"top":false,"bottom":true,"height":false}));
    assert_eq!(eng_added["analysis"]["parts"][1]["node_occupancy"], json!({"top":"occupied","bottom":"occupied"}));
    assert_eq!(eng_added["analysis"]["parts"][1]["geometry_locks"], json!({"top":true,"bottom":true,"height":true}));
    assert_eq!(eng_added["analysis"]["parts"][2]["node_occupancy"], json!({"top":"occupied","bottom":"free"}));
    assert_eq!(eng_added["analysis"]["parts"][2]["geometry_locks"], json!({"top":true,"bottom":false,"height":false}));

    // v5: radius edits are allowed even on occupied nodes; radius is never locked by occupancy.
    // But height edits with both tank ends occupied are rejected.
    let rej = cs(&mut ed, json!({"id":5,"op":"set_geometry","uid":1,"height_m":4.8}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("node_occupied"));
    assert_eq!(rej["revision"], json!(rev));
    let msg = rej["error"]["message"].as_str().unwrap();
    assert!(msg.contains("top") && msg.contains("bottom") && msg.contains("occupied") && (msg.contains("detach") || msg.contains("remove")), "{msg}");

    // Root has an occupied bottom (tank) and a free top: extend_end="top" is allowed while
    // extend_end="bottom" (moving the occupied bottom plane) is rejected with the node detail.
    let rej = cs(&mut ed, json!({"id":6,"op":"set_geometry","uid":0,"height_m":3.0,"extend_end":"bottom"}));
    assert_eq!(rej["ok"], json!(false));
    assert_eq!(rej["error"]["code"], json!("node_occupied"));
    assert_eq!(rej["revision"], json!(rev));
    let msg = rej["error"]["message"].as_str().unwrap();
    assert!(msg.contains("bottom") && msg.contains("occupied") && msg.contains("child uid 1"), "{msg}");

    // Rejections preserve revision and state.
    assert_eq!(cs(&mut ed, json!({"id":7,"op":"get_state"}))["craft"], eng_added["craft"]);

    // Root has bottom occupied by tank and top free: stretching top keeps the bottom plane fixed
    // and leaves the attached tank/engine subtree positions unchanged in craft-local coordinates.
    let ctrl_before = eng_added["craft"]["parts"][0].clone();
    let tank_before = eng_added["craft"]["parts"][1].clone();
    let eng_before = eng_added["craft"]["parts"][2].clone();
    let old_h = ctrl_before["height_m"].as_f64().unwrap();
    let old_center = ctrl_before["position_local_m"][1].as_f64().unwrap();
    let old_bottom = old_center - old_h * 0.5;
    let new_h = old_h + 1.0;
    let grown = cs(&mut ed, json!({"id":10,"op":"set_geometry","uid":0,"height_m":new_h}));
    assert_eq!(grown["ok"], json!(true), "free-top stretch failed {grown}");
    let ctrl_after = &grown["craft"]["parts"][0];
    let new_center = ctrl_after["position_local_m"][1].as_f64().unwrap();
    close(new_center, old_bottom + new_h * 0.5, 1e-9);
    close(new_center - new_h * 0.5, old_bottom, 1e-9);
    close(grown["craft"]["parts"][1]["position_local_m"][1].as_f64().unwrap(),
          tank_before["position_local_m"][1].as_f64().unwrap(), 1e-9);
    close(grown["craft"]["parts"][2]["position_local_m"][1].as_f64().unwrap(),
          eng_before["position_local_m"][1].as_f64().unwrap(), 1e-9);
    // Analysis coordinates match craft.parts[] here (root moves, occupied bottom plane and
    // attached tank/engine subtree stay fixed in the same craft-local frame).
    close(grown["analysis"]["parts"][0]["position_local_m"][1].as_f64().unwrap(), new_center, 1e-9);
    close(grown["analysis"]["parts"][1]["position_local_m"][1].as_f64().unwrap(),
          tank_before["position_local_m"][1].as_f64().unwrap(), 1e-9);
    close(grown["analysis"]["parts"][2]["position_local_m"][1].as_f64().unwrap(),
          eng_before["position_local_m"][1].as_f64().unwrap(), 1e-9);

    // Detaching the child unlocks tank bottom while top remains occupied.
    let removed = cs(&mut ed, json!({"id":11,"op":"remove_part","uid":2}));
    assert_eq!(removed["ok"], json!(true), "engine remove failed {removed}");
    assert_eq!(removed["analysis"]["parts"][1]["node_occupancy"], json!({"top":"occupied","bottom":"free"}));
    assert_eq!(removed["analysis"]["parts"][1]["geometry_locks"], json!({"top":true,"bottom":false,"height":false}));

    // Free bottom edit now succeeds, including an unchanged occupied top radius in the payload,
    // while the occupied top plane and controller subtree stay fixed.
    let tank_top_before = eng_added["craft"]["parts"][1]["position_local_m"][1].as_f64().unwrap() + 4.0 * 0.5;
    let edited = cs(&mut ed, json!({"id":12,"op":"set_geometry","uid":1,"r_bottom_m":1.15,"r_top_m":1.0,"height_m":4.6}));
    assert_eq!(edited["ok"], json!(true), "unlocked tank edit failed {edited}");
    let tank_new_h = edited["craft"]["parts"][1]["height_m"].as_f64().unwrap();
    close(tank_new_h, 4.6, 1e-9);
    assert_eq!(edited["craft"]["parts"][1]["r_bottom_m"], json!(1.15));
    let tank_center = edited["craft"]["parts"][1]["position_local_m"][1].as_f64().unwrap();
    close(tank_center + tank_new_h * 0.5, tank_top_before, 1e-9);
}

#[test]
fn v4_com_updates_with_fuel_and_gimbal_torque_uses_pivot() {
    let state = build_mvp(None);
    let pkg = pkg_from_craft(state["craft"].clone(), "comgimbal");
    let mut sim = sim_from_pkg(pkg, |sc| {
        let cr = contact_radius(sc);
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + cr + 3000.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 0.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 5);
    let d0 = derived(&mut sim, 1);
    let m0 = d0["mass_kg"].as_f64().unwrap();
    let com0 = vec3(&d0["com_local_m"]);
    sim.execute("test", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None }).unwrap();
    sim.execute("test", Command::ActivateNextStage { entity: 1 }).unwrap();
    step(&mut sim, 80);
    let d1 = derived(&mut sim, 1);
    let m1 = d1["mass_kg"].as_f64().unwrap();
    let com1 = vec3(&d1["com_local_m"]);
    assert!(m1 < m0 - 50.0, "fuel must burn: {m0} -> {m1}");
    assert!(com1.y > com0.y + 1e-4, "COM must rise as propellant burns: {:?} -> {:?}", com0.to_array(), com1.to_array());
    assert!(com1.is_finite());

    // Hold a +5 deg gimbal for a single tick and verify r(from COM) x F torque.
    let pitch = 5.0_f64;
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let st = e.engine_states.get_mut(&2).unwrap();
        st.gimbal_pitch_deg = pitch;
        st.gimbal_yaw_deg = 0.0;
        e.body.ang_vel = Vec3::ZERO;
    }
    let inv_i = sim.world.state.get(1).unwrap().body.inv_inertia;
    let d_before = derived(&mut sim, 1);
    let eng0 = d_before["engines"][0].clone();
    assert!((eng0["thrust_n"].as_f64().unwrap() - 0.0).abs() > 1000.0);
    step(&mut sim, 1);
    let w = sim.world.state.get(1).unwrap().body.ang_vel;
    let d2 = derived(&mut sim, 1);
    let eng = d2["engines"][0].clone();
    let com = vec3(&d2["com_local_m"]);
    let pivot_v4 = vec3(&eng["gimbal_pivot_local_m"]);
    let exit_v4 = vec3(&eng["nozzle_exit_local_m"]);
    let thrust_v4 = vec3(&eng["thrust_dir_local"]);
    let exhaust_v4 = vec3(&eng["exhaust_dir_local"]);
    let force_v4 = thrust_v4 * eng["thrust_n"].as_f64().unwrap();
    let tau_v4 = (pivot_v4 - com).cross(force_v4);
    let tau_legacy = v4::v4_to_legacy(tau_v4);
    let dw_theory = inv_i.mul_vec(tau_legacy) * 0.05;
    assert!((w - dw_theory).norm() < 1e-3, "sim {:?} theory {:?}", w.to_array(), dw_theory.to_array());
    // v4 local geometry/direction self-consistency.
    let nozzle_len = eng["nozzle_length_m"].as_f64().unwrap();
    close((exit_v4 - pivot_v4).norm(), nozzle_len, 1e-6);
    close((thrust_v4 + exhaust_v4).norm(), 0.0, 1e-9);
    assert!(thrust_v4.y > 0.95, "vertical thrust should be +Y in craft-local: {:?}", thrust_v4.to_array());
    assert!(exit_v4.y < pivot_v4.y, "nozzle exit is below pivot in v4 +Y up");
    // Legacy alias still available and equivalent to v4 torque.
    let pivot_legacy = vec3(&eng["gimbal_pivot_legacy_m"]);
    let force_legacy = vec3(&eng["thrust_dir_body"]) * eng["thrust_n"].as_f64().unwrap();
    let tau_legacy_alias = pivot_legacy.cross(force_legacy);
    assert!((tau_legacy_alias - tau_legacy).norm() < 1e-3);
}

#[test]
fn v4_nozzle_length_changes_mass_isp_and_directions() {
    let mut ed = CraftEditor::new();
    cs(&mut ed, json!({"id":1,"op":"new"}));
    cs(&mut ed, json!({"id":2,"op":"add_part","def":"tank_steel_kerolox","attach_to":{"uid":0,"node":"bottom"}}));
    let a0 = cs(&mut ed, json!({"id":3,"op":"add_part","def":"engine_kerolox_liquid","attach_to":{"uid":1,"node":"bottom"}}));
    let r = cs(&mut ed, json!({"id":4,"op":"set_property","uid":2,"key":"nozzle_length_m","value":1.8}));
    assert_eq!(r["ok"], json!(true));
    let eng0 = &a0["analysis"]["parts"][2];
    let eng1 = &r["analysis"]["parts"][2];
    assert!(eng1["dry_mass_kg"].as_f64().unwrap() > eng0["dry_mass_kg"].as_f64().unwrap() + 100.0);
    assert!(eng1["height_m"].as_f64().unwrap() > eng0["height_m"].as_f64().unwrap() + 0.9);
    let eta0 = eng0["engine_geometry"]["divergence_efficiency"].as_f64().unwrap();
    let eta1 = eng1["engine_geometry"]["divergence_efficiency"].as_f64().unwrap();
    assert!(eta1 > eta0, "longer nozzle improves divergence eta: {eta0} -> {eta1}");
    assert!(r["analysis"]["isp_vac_s"].as_f64().unwrap() > a0["analysis"]["isp_vac_s"].as_f64().unwrap());
    assert!(r["analysis"]["total_thrust_vac_n"].as_f64().unwrap() > a0["analysis"]["total_thrust_vac_n"].as_f64().unwrap());

    // Static runtime directions with an active thrust: local geometry aligns with nozzle length.
    let pkg = pkg_from_craft(r["craft"].clone(), "nozzle");
    let mut sim = sim_from_pkg(pkg, |sc| {
        let cr = contact_radius(sc);
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + cr + 3000.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 0.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 5);
    sim.execute("test", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None }).unwrap();
    sim.execute("test", Command::ActivateNextStage { entity: 1 }).unwrap();
    step(&mut sim, 3);
    let d = derived(&mut sim, 1);
    let e = &d["engines"][0];
    let pivot = vec3(&e["gimbal_pivot_local_m"]);
    let exit = vec3(&e["nozzle_exit_local_m"]);
    let thrust = vec3(&e["thrust_dir_local"]);
    let exhaust = vec3(&e["exhaust_dir_local"]);
    close((exit - pivot).norm(), 1.8, 1e-5);
    close((thrust + exhaust).norm(), 0.0, 1e-9);
    assert!(e["thrust_n"].as_f64().unwrap() > 1000.0);
    assert!(e["active"] == json!(true));
    assert_eq!(d["coordinate_system"], json!("craft_local"));
    assert!(d["attitude"].as_array().unwrap().len() == 4);
}

#[test]
fn v4_collision_damage_explosion_and_debris_settle() {
    let state = build_mvp(None);
    let pkg = pkg_from_craft(state["craft"].clone(), "crash");
    let mut sim = sim_from_pkg(pkg, |sc| {
        let cr = contact_radius(sc);
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + cr + 25.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": -45.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 1800);
    let evs = events(&mut sim);
    let kinds: Vec<&str> = evs.iter().filter_map(|e| e["kind"].as_str()).collect();
    assert!(kinds.contains(&"PartDamaged"), "expected PartDamaged in {:?}", kinds);
    assert!(kinds.contains(&"PartDestroyed"), "expected PartDestroyed in {:?}", kinds);
    assert!(kinds.contains(&"Explosion"), "expected tank Explosion in {:?}", kinds);
    assert!(kinds.contains(&"GroundContact"), "expected GroundContact");
    let gc = evs.iter().find(|e| e["kind"] == "GroundContact").unwrap();
    let pts = gc["data"]["points"].as_array().unwrap();
    assert!(!pts.is_empty());
    assert!(pts[0].get("part_uid").is_some());
    assert!(pts[0].get("position_local_m").is_some());
    assert!(pts[0].get("position_body_frame_m").is_some());
    let pd = evs.iter().find(|e| e["kind"] == "PartDamaged").unwrap();
    for k in ["uid", "def", "hp", "max_hp", "damage", "cause"] {
        assert!(pd["data"].get(k).is_some(), "PartDamaged missing {k}: {pd}");
    }
    let expl = evs.iter().find(|e| e["kind"] == "Explosion").unwrap();
    for k in ["uid", "def", "position_local_m", "radius_m", "propellant_mass_kg", "energy_j", "blast_impulse_n_s"] {
        assert!(expl["data"].get(k).is_some(), "Explosion missing {k}: {expl}");
    }
    assert!(expl["data"]["energy_j"].as_f64().unwrap() > 0.0);
    assert!(expl["data"]["propellant_mass_kg"].as_f64().unwrap() > 0.0);
    assert!(expl["data"]["blast_impulse_n_s"].as_f64().unwrap().is_finite());
    // Chain explosions are bounded.
    assert!(evs.iter().filter(|e| e["kind"] == "Explosion").count() <= 4, "chain cap exceeded");
    assert!(
        !kinds.contains(&"SpeedLimitClamped"),
        "collision/debris must not hit the relativistic speed clamp"
    );
    assert!(
        evs.iter().filter(|e| e["kind"] == "PartDamaged").count() < 50,
        "resting contacts must not accumulate damage every tick"
    );
    // All resulting bodies are finite; fully destroyed inert wreck markers are frozen,
    // while at least one live debris body (the ctrl pod) survives, falls and settles.
    let ids: Vec<u32> = sim.world.state.entities.keys().copied().collect();
    assert!(ids.len() >= 1);
    let mut live_ctrl_settled = false;
    for id in &ids {
        let e = sim.world.state.get(*id).unwrap();
        assert!(e.frame_pos().is_finite() && e.body.vel.is_finite() && e.body.mass.is_finite(), "non-finite entity {id}");
        let d = derived(&mut sim, *id);
        let speed = d["speed_m_s"].as_f64().unwrap();
        assert!(speed < 3.0, "entity {id} not settled: speed {speed}");
        if *id != 1 {
            assert!(d["altitude_m"].as_f64().unwrap() >= -1.0, "debris {id} below ground: {}", d["altitude_m"]);
        }
        if d["parts"].as_array().map(|ps| ps.iter().any(|p| p["def"] == "ctrl_uncrewed" && p["alive"] == true)).unwrap_or(false) {
            assert_eq!(d["landed"], json!(true), "live control pod debris should land");
            assert!(d["mass_kg"].as_f64().unwrap() > 200.0, "ctrl debris mass: {}", d["mass_kg"]);
            live_ctrl_settled = true;
        }
    }
    assert!(live_ctrl_settled, "expected surviving control-pod debris after explosion");
}

#[test]
fn v4_no_auto_intervention_on_touchdown_crash_or_controller_loss() {
    let state = build_mvp(Some(0.55));
    let pkg = pkg_from_craft(state["craft"].clone(), "noauto");
    let mut sim = sim_from_pkg(pkg, |sc| {
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 2);
    sim.execute("test", Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None }).unwrap();
    sim.execute("test", Command::ActivateNextStage { entity: 1 }).unwrap();
    step(&mut sim, 60);
    let d_air = derived(&mut sim, 1);
    assert_eq!(d_air["launch_clamp"], json!(false), "clamp releases at >1.02 TWR: {d_air}");
    assert_eq!(d_air["engines"][0]["active"], json!(true), "engine should ignite on pad");
    assert!(d_air["engines"][0]["thrust_n"].as_f64().unwrap() > 1000.0);
    // Put the vehicle into a gentle touchdown while still commanding full throttle.
    {
        let cr: f64 = sim.world.state.get(1).unwrap().tags.get("contact_radius").and_then(|v| v.parse().ok()).unwrap_or(0.0);
        let e = sim.world.state.get_mut(1).unwrap();
        let dir = e.frame_pos().normalized();
        e.set_frame_pos(dir * (R_EARTH + cr + 0.02));
        e.body.vel = -dir * 1.0;
    }
    let mut saw_gc = false;
    for _ in 0..60 {
        step(&mut sim, 2);
        let evs = events(&mut sim);
        if evs.iter().any(|e| e["kind"] == "GroundContact") { saw_gc = true; break; }
    }
    assert!(saw_gc, "expected touchdown GroundContact");
    let d_land = derived(&mut sim, 1);
    assert_eq!(d_land["launch_clamp"], json!(false), "clamp must not re-engage after touchdown");
    assert_eq!(d_land["engines"][0]["active"], json!(true), "touchdown must not shut down engine: {d_land}");
    assert!(d_land["engines"][0]["thrust_n"].as_f64().unwrap() > 1000.0);
    let e = sim.world.state.get(1).unwrap();
    close(e.control.throttle, 1.0, 1e-9);
    // Global crashed / structure_failed flags are informational only.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        e.tags.insert("crashed".into(), "true".into());
        e.tags.insert("structure_failed".into(), "true".into());
    }
    step(&mut sim, 5);
    let d_tag = derived(&mut sim, 1);
    assert_eq!(d_tag["engines"][0]["active"], json!(true), "crashed/structure_failed must not cut thrust");
    assert!(d_tag["engines"][0]["thrust_n"].as_f64().unwrap() > 1000.0);
    assert_eq!(d_tag["control_authority"], json!(true), "live controller keeps authority");
    close(sim.world.state.get(1).unwrap().control.throttle, 1.0, 1e-9);

    // Controller loss removes control authority; engine remains governed independently by own HP/feed/throttle.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let a = e.assembly.as_mut().unwrap();
        let p = a.parts.iter_mut().find(|p| p.uid == 0).unwrap();
        p.hp = 0.0;
        p.destroyed = true;
    }
    step(&mut sim, 1);
    let d_ctrl_dead = derived(&mut sim, 1);
    assert_eq!(d_ctrl_dead["control_authority"], json!(false));
    assert_eq!(d_ctrl_dead["engines"][0]["active"], json!(true), "engine independent of controller HP");
    // Engine HP 0 removes thrust.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let a = e.assembly.as_mut().unwrap();
        let p = a.parts.iter_mut().find(|p| p.uid == 2).unwrap();
        p.hp = 0.0;
        p.destroyed = true;
    }
    step(&mut sim, 1);
    let d_eng_dead = derived(&mut sim, 1);
    assert_eq!(d_eng_dead["engines"][0]["active"], json!(false));
    close(d_eng_dead["engines"][0]["thrust_n"].as_f64().unwrap(), 0.0, 1e-9);
}

#[test]
fn v4_trajectory_query_suborbital_history_and_prediction() {
    let state = build_mvp(Some(0.5));
    let pkg = pkg_from_craft(state["craft"].clone(), "traj");
    let mut sim = sim_from_pkg(pkg, |sc| {
        let cr = contact_radius(sc);
        sc["entities"][0]["pos"] = json!({"x": R_EARTH + cr + 5000.0, "y": 0.0, "z": 0.0});
        sc["entities"][0]["vel"] = json!({"x": 500.0, "y": 0.0, "z": 0.0});
        sc["domains"]["flight_control"]["enabled"] = json!(false);
    });
    step(&mut sim, 1600); // 80 s: ascent, apex (~51 s) and early descent
    let tr = sim.query("test", Query::Trajectory { entity: Some(1), history_seconds: 600.0 }).unwrap();
    assert_eq!(tr["frame"], json!("eci"));
    assert_eq!(tr["body"], json!("Earth"));
    close(tr["earth_radius_m"].as_f64().unwrap(), R_EARTH, 1.0);
    close(tr["mu_m3_s2"].as_f64().unwrap(), 398600441800000.0, 1.0e9);
    for k in ["position_eci_m", "velocity_eci_m_s"] {
        assert_eq!(tr[k].as_array().unwrap().len(), 3);
        assert!(tr[k].as_array().unwrap().iter().all(|x| x.as_f64().unwrap().is_finite()));
    }
    let alt = tr["altitude_m"].as_f64().unwrap();
    let speed = tr["speed_m_s"].as_f64().unwrap();
    assert!(alt.is_finite() && alt > 1000.0, "altitude {alt}");
    assert!(speed.is_finite() && speed > 100.0, "speed {speed}");
    // Suborbital ellipse with apoapsis above current and periapsis below the surface.
    let apo = tr["apoapsis_altitude_m"].as_f64().unwrap();
    let peri = tr["periapsis_altitude_m"].as_f64().unwrap();
    assert!(apo > alt, "apo {apo} should exceed current alt {alt}");
    assert!(peri < 0.0, "suborbital periapsis should be below surface: {peri}");
    let hist = tr["history"].as_array().unwrap();
    assert!(hist.len() > 20, "history too short: {}", hist.len());
    let mut last = f64::NEG_INFINITY;
    let mut hist_max_alt = f64::NEG_INFINITY;
    let mut hist_last_alt = 0.0_f64;
    for h in hist {
        let t = h["t_rel_s"].as_f64().unwrap();
        assert!(t.is_finite() && t > last - 1e-9, "history time not monotonic: {last} -> {t}");
        last = t;
        let p = vec3(&h["position_eci_m"]);
        assert!(p.is_finite());
        let a = p.norm() - R_EARTH;
        hist_max_alt = hist_max_alt.max(a);
        hist_last_alt = a;
    }
    assert!(last.abs() < 1e-6 || last == 0.0, "history should end at t_rel 0: {last}");
    assert!(hist_max_alt > 15_000.0, "history should cover ballistic apex: {hist_max_alt}");
    assert!(hist_last_alt < hist_max_alt - 500.0, "history should include descent: apex {hist_max_alt} last {hist_last_alt}");
    let pred = tr["predicted"].as_array().unwrap();
    assert!(pred.len() > 8, "prediction too short: {}", pred.len());
    let mut last_t = f64::NEG_INFINITY;
    let mut pred_max_alt = f64::NEG_INFINITY;
    let mut pred_end_alt = f64::INFINITY;
    for p in pred {
        let t = p["t_rel_s"].as_f64().unwrap();
        assert!(t.is_finite() && t > last_t, "predicted time not strictly increasing: {last_t} -> {t}");
        last_t = t;
        let pos = vec3(&p["position_eci_m"]);
        assert!(pos.is_finite());
        let a = pos.norm() - R_EARTH;
        pred_max_alt = pred_max_alt.max(a);
        pred_end_alt = a;
    }
    assert!(pred_max_alt >= alt, "prediction max alt {pred_max_alt} < current {alt}");
    assert!(pred_end_alt <= 5.0 || last_t > 1000.0, "predicted arc should land: end alt {pred_end_alt}, t {last_t}");
}
