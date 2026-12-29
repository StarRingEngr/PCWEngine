//! Core v2 acceptance tests: native catalog parameters, multi-engine propulsion and nozzle
//! physics, stage_plan state machine, flight control, full aerodynamic model and CraftAnalysis.

use pcw_core::builder::PartCatalog;
use pcw_core::command::{Command, Query};
use pcw_core::domain::atmosphere::{density_at_altitude, pressure_at_altitude, SEA_LEVEL_PRESSURE_PA};
use pcw_core::domain::propulsion::{operating_point, STANDARD_GRAVITY};
use pcw_core::domain::flight_control::{decompose_target_quat, target_quat_from_az_el_roll};
use pcw_core::math::{Quat, Vec3};
use pcw_core::scenario::Scenario;
use pcw_core::Simulation;
use serde_json::{json, Value};

const BENCH_SCENARIO: &str = include_str!("../../../scenarios/new_benchmark.scenario.json");
const LEGACY_SCENARIO: &str = include_str!("../../../scenarios/rocket_first_flight.json");

fn bench_value() -> Value {
    serde_json::from_str(BENCH_SCENARIO).unwrap()
}

fn bench_scenario() -> Scenario {
    serde_json::from_str(BENCH_SCENARIO).unwrap()
}

fn bench_sim() -> Simulation {
    Simulation::new(&bench_scenario()).unwrap()
}

fn derived(sim: &mut Simulation, entity: u32) -> Value {
    sim.query("test", Query::Derived { entity }).unwrap()
}

fn send(sim: &mut Simulation, cmd: Command) -> Result<Value, String> {
    sim.execute("test", cmd)
}

fn input(
    sim: &mut Simulation,
    entity: u32,
    throttle: Option<f64>,
    pitch: Option<f64>,
    yaw: Option<f64>,
    roll: Option<f64>,
) -> Result<Value, String> {
    send(
        sim,
        Command::SendInput {
            entity,
            throttle,
            pitch,
            yaw,
            roll,
        },
    )
}

fn step(sim: &mut Simulation, ticks: u64) {
    send(sim, Command::Step { ticks }).unwrap();
}

fn close(a: f64, b: f64, tol: f64) {
    assert!((a - b).abs() <= tol, "expected {a} ~= {b} (tol {tol})");
}

#[test]
fn catalog_native_defs_and_property_schema() {
    let cat = PartCatalog::builtin();
    let capsule = cat.get("capsule_mk2").unwrap();
    assert_eq!(capsule.dry_mass, 950.0);
    assert!(capsule.resources.contains_key("power"));
    assert!(!capsule.resources.contains_key("propellant"));
    assert_eq!(capsule.resources.get("power").unwrap().density, 0.0);

    let crew = cat.get("crew_member").unwrap();
    assert_eq!(crew.dry_mass, 80.0);
    assert_eq!(crew.metadata.get("render").map(String::as_str), Some("false"));

    let chute = cat.get("parachute_canister").unwrap();
    assert_eq!(chute.dry_mass, 65.0);
    let ps = chute.parachute.as_ref().expect("parachute spec");
    assert_eq!(ps.canopy_area_m2, 60.0);
    assert_eq!(ps.drag_coefficient, 1.4);

    let tank = cat.get("fuel_tank_medium").unwrap();
    assert_eq!(tank.dry_mass, 420.0);
    let kr = tank.resources.get("kerolox").unwrap();
    assert_eq!(kr.capacity, 6400.0);
    assert_eq!(kr.density, 1.0);

    let engine = cat.get("engine_chem_m2").unwrap();
    assert_eq!(engine.dry_mass, 560.0);
    assert_eq!(engine.nozzle_exit_radius_m, Some(0.17));
    let es = engine.engine.as_ref().unwrap();
    assert_eq!(es.thrust_vac, 130_000.0);
    assert_eq!(es.isp_vac, 290.0);
    assert_eq!(es.propellant, "kerolox");
    assert_eq!(es.propellant_kind, "kerolox");
    assert_eq!(es.nozzle_area_ratio, 8.0);
    assert_eq!(es.chamber_pressure_pa, 4_320_826.0);
    assert_eq!(es.nozzle_exit_radius_m, 0.17);
    assert_eq!(es.design_altitude_m, 2800.0);
    assert_eq!(es.gamma, 1.2);
    assert_eq!(es.min_throttle, 0.4);
    assert_eq!(es.throttle_response_time_s, 0.12);
    assert_eq!(es.gimbal_max_deg, 8.0);
    assert_eq!(es.gimbal_max_rate_deg_s, 20.0);
    assert_eq!(es.gimbal_response_time_s, 0.08);
    assert!(es.has_nozzle_model());

    // Every native catalog part exposes a read-only property schema with unique keys.
    for id in [
        "capsule_mk2",
        "parachute_canister",
        "fuel_tank_medium",
        "engine_chem_m2",
        "crew_member",
    ] {
        let def = cat.get(id).unwrap();
        let schema = def.build_property_schema().expect("native part has property schema");
        assert!(schema.len() >= 2, "{} schema too small", def.id);
        let mut keys = std::collections::BTreeSet::new();
        for f in &schema {
            assert!(keys.insert(f.key.clone()), "duplicate key {} on {}", f.key, def.id);
            if f.key == "fill" {
                assert!(f.editable, "fill is the v3 editable placement property");
            } else {
                assert!(!f.editable, "property_schema fields are read-only descriptors");
            }
            assert!(!f.label.is_empty() && !f.group.is_empty());
            assert!(matches!(f.kind.as_str(), "number" | "integer" | "boolean" | "string" | "enum" | "resource"));
        }
    }
    let eng_keys: Vec<String> = engine
        .property_schema
        .as_ref()
        .unwrap()
        .iter()
        .map(|f| f.key.clone())
        .collect();
    for k in [
        "dry_mass_kg",
        "thrust_vac_n",
        "isp_vac_s",
        "propellant_kind",
        "nozzle_area_ratio",
        "chamber_pressure_pa",
        "nozzle_exit_radius_m",
        "design_altitude_m",
        "gamma",
        "min_throttle",
        "gimbal_max_deg",
        "gimbal_max_rate_deg_s",
        "throttle_response_time_s",
        "gimbal_response_time_s",
    ] {
        assert!(eng_keys.contains(&k.to_string()), "missing engine schema key {k}");
    }
    let pk = engine
        .property_schema
        .as_ref()
        .unwrap()
        .iter()
        .find(|f| f.key == "propellant_kind")
        .unwrap();
    assert_eq!(pk.kind, "enum");
    assert!(pk.options.iter().any(|o| o == "kerolox"));
    let tank_keys: Vec<String> = tank.property_schema.as_ref().unwrap().iter().map(|f| f.key.clone()).collect();
    assert!(tank_keys.iter().any(|k| k.contains("kerolox")));
    let chute_keys: Vec<String> = chute.property_schema.as_ref().unwrap().iter().map(|f| f.key.clone()).collect();
    assert!(chute_keys.iter().any(|k| k.contains("canopy_area")));
    // Old catalog parts stay registered and unchanged for legacy scenarios.
    let old_engine = cat.get("engine_chem_m").unwrap().engine.as_ref().unwrap();
    assert_eq!(old_engine.thrust_vac, 60_000.0);
    assert_eq!(old_engine.isp_vac, 345.0);
    assert!(!old_engine.has_nozzle_model());
}

#[test]
fn craft_analysis_parts_stages_environment_and_derived_init() {
    let mut sim = bench_sim();
    let ca = sim.query("test", Query::CraftAnalysis { entity: 1 }).unwrap();
    close(ca["wet_mass_kg"].as_f64().unwrap(), 8475.0, 1e-6);
    close(ca["dry_mass_kg"].as_f64().unwrap(), 2075.0, 1e-6);
    close(ca["propellant_kg"].as_f64().unwrap(), 6400.0, 1e-6);
    close(ca["propellant_capacity_kg"].as_f64().unwrap(), 6400.0, 1e-6);
    assert_eq!(ca["engine_count"], 1);
    assert_eq!(ca["part_count"], 5);
    close(ca["total_thrust_vac_n"].as_f64().unwrap(), 130_000.0, 1e-6);
    close(ca["total_thrust_sl_n"].as_f64().unwrap(), 120_800.497794, 1e-3);
    close(ca["isp_vac_s"].as_f64().unwrap(), 290.0, 1e-9);
    close(ca["isp_sl_s"].as_f64().unwrap(), 269.4780335, 1e-4);
    close(ca["twr_sea_level"].as_f64().unwrap(), 1.453477595, 1e-5);
    close(ca["delta_v_vac_m_s"].as_f64().unwrap(), 4001.861005, 1e-2);
    assert_eq!(ca["environment"]["body"], "Earth");
    close(ca["environment"]["sea_level_pressure_pa"].as_f64().unwrap(), 101_325.0, 1e-9);
    close(ca["environment"]["surface_gravity_m_s2"].as_f64().unwrap(), 9.8202505, 1e-4);

    let parts = ca["parts"].as_array().unwrap();
    assert_eq!(parts.len(), 5);
    let mut dry_sum = 0.0;
    let mut wet_sum = 0.0;
    let mut prop_sum = 0.0;
    for p in parts {
        dry_sum += p["dry_mass_kg"].as_f64().unwrap();
        wet_sum += p["wet_mass_kg"].as_f64().unwrap();
        prop_sum += p["propellant_mass_kg"].as_f64().unwrap();
        close(
            p["wet_mass_kg"].as_f64().unwrap(),
            p["dry_mass_kg"].as_f64().unwrap() + p["propellant_mass_kg"].as_f64().unwrap(),
            1e-6,
        );
        close(
            p["propellant_capacity_kg"].as_f64().unwrap(),
            p["propellant_mass_kg"].as_f64().unwrap(),
            1e-6,
        );
    }
    close(dry_sum, ca["dry_mass_kg"].as_f64().unwrap(), 1e-6);
    close(wet_sum, ca["wet_mass_kg"].as_f64().unwrap(), 1e-6);
    close(prop_sum, ca["propellant_kg"].as_f64().unwrap(), 1e-6);
    // Per-part dry masses match the native catalog definitions.
    assert_eq!(parts[0]["def"], "capsule_mk2");
    close(parts[0]["dry_mass_kg"].as_f64().unwrap(), 950.0, 1e-9);
    close(parts[1]["dry_mass_kg"].as_f64().unwrap(), 65.0, 1e-9);
    close(parts[2]["dry_mass_kg"].as_f64().unwrap(), 420.0, 1e-9);
    close(parts[3]["dry_mass_kg"].as_f64().unwrap(), 560.0, 1e-9);
    close(parts[4]["dry_mass_kg"].as_f64().unwrap(), 80.0, 1e-9);

    let stages = ca["stages"].as_array().unwrap();
    assert_eq!(stages.len(), 2);
    assert_eq!(stages[0]["index"], 0);
    assert_eq!(stages[0]["name"], "第一级");
    assert_eq!(stages[0]["engine_count"], 1);
    close(stages[0]["propellant_kg"].as_f64().unwrap(), 6400.0, 1e-6);
    close(stages[0]["wet_mass_kg"].as_f64().unwrap(), 8475.0, 1e-6);
    close(stages[0]["thrust_vac_n"].as_f64().unwrap(), 130_000.0, 1e-6);
    close(stages[0]["thrust_sl_n"].as_f64().unwrap(), 120_800.497794, 1e-3);
    close(stages[0]["twr_sl"].as_f64().unwrap(), 1.453477595, 1e-5);
    close(stages[0]["delta_v_vac_m_s"].as_f64().unwrap(), 4001.861005, 1e-2);
    close(stages[0]["burn_time_s"].as_f64().unwrap(), 140.0087877, 1e-4);
    // Physical separation is not implemented: later stages carry no propellant/engines/delta-v.
    assert_eq!(stages[1]["index"], 1);
    assert_eq!(stages[1]["engine_count"], 0);
    close(stages[1]["propellant_kg"].as_f64().unwrap(), 0.0, 1e-9);
    close(stages[1]["thrust_vac_n"].as_f64().unwrap(), 0.0, 1e-9);
    close(stages[1]["delta_v_vac_m_s"].as_f64().unwrap(), 0.0, 1e-9);
    close(stages[1]["burn_time_s"].as_f64().unwrap(), 0.0, 1e-9);

    // Stage plan query before activation.
    let sp = sim.query("test", Query::StagePlan { entity: 1 }).unwrap();
    assert_eq!(sp["has_plan"], true);
    assert_eq!(sp["current_stage"], -1);
    assert_eq!(sp["next_stage"], 0);
    assert_eq!(sp["completed"], false);
    assert_eq!(sp["stages"].as_array().unwrap().len(), 2);

    // Derived initial state carries all new v2 fields, with no missing keys.
    let d = derived(&mut sim, 1);
    assert_eq!(d["current_stage"], -1);
    assert_eq!(d["next_stage"], 0);
    close(d["ambient_pressure_pa"].as_f64().unwrap(), 101267.029257, 1e-4);
    let target = &d["attitude_target"];
    assert_eq!(target["frame"], "local_enu");
    close(target["azimuth_deg"].as_f64().unwrap(), 0.0, 1e-9);
    close(target["elevation_deg"].as_f64().unwrap(), 90.0, 1e-9);
    close(target["roll_deg"].as_f64().unwrap(), 0.0, 1e-9);
    let q = target["quat_body_to_frame"].as_array().unwrap();
    close(q[1].as_f64().unwrap(), 0.7071067811865476, 1e-12);
    close(q[2].as_f64().unwrap(), 0.7071067811865476, 1e-12);
    close(d["attitude_error_deg"].as_f64().unwrap(), 0.0, 1e-6);
    assert!(d["actuators"]["gimbal_saturated"].is_boolean());
    let engs = d["engines"].as_array().unwrap();
    assert_eq!(engs.len(), 1);
    let e0 = &engs[0];
    assert_eq!(e0["uid"], 3);
    assert_eq!(e0["active"], false);
    close(e0["thrust_n"].as_f64().unwrap(), 0.0, 1e-9);
    assert_eq!(e0["area_ratio"], 8.0);
    close(e0["exit_radius_m"].as_f64().unwrap(), 0.17, 1e-12);
    close(e0["design_altitude_m"].as_f64().unwrap(), 2800.0, 1e-9);
    assert_eq!(e0["propellant_kind"], "kerolox");
    close(e0["exit_velocity_m_s"].as_f64().unwrap(), 2699.1587119, 1e-3);
    for k in [
        "uid", "active", "throttle", "thrust_n", "mass_flow_kg_s", "chamber_pressure_pa",
        "exit_pressure_pa", "ambient_pressure_pa", "area_ratio", "exit_radius_m",
        "exit_velocity_m_s", "design_altitude_m", "propellant_kind", "gimbal_pitch_deg",
        "gimbal_yaw_deg", "gimbal_saturated",
    ] {
        assert!(e0.get(k).is_some(), "Derived.engines missing {k}");
    }
    let chutes = d["parachutes"].as_array().unwrap();
    assert_eq!(chutes.len(), 1);
    assert_eq!(chutes[0]["uid"], 1);
    assert_eq!(chutes[0]["deployed"], false);
    close(chutes[0]["canopy_area_m2"].as_f64().unwrap(), 60.0, 1e-9);
    close(chutes[0]["drag_coefficient"].as_f64().unwrap(), 1.4, 1e-9);
}

#[test]
fn nozzle_thermodynamic_table_and_design_altitude() {
    let cat = PartCatalog::builtin();
    let spec = cat.get("engine_chem_m2").unwrap().engine.clone().unwrap();
    assert_eq!(pressure_at_altitude(SEA_LEVEL_PRESSURE_PA, 8500.0, 200_000.0, 0.0), 101_325.0);
    close(
        density_at_altitude(1.225, 8500.0, 200_000.0, 0.0),
        1.225,
        1e-12,
    );
    assert_eq!(pressure_at_altitude(101_325.0, 8500.0, 200_000.0, 250_000.0), 0.0);

    let rows = [
        (0.0, 101_325.0, 72_887.810078, 0.7193467563, 120_800.497794),
        (3000.0, 71_192.821809, 72_887.810078, 1.023808415, 123_536.259351),
        (10_000.0, 31_245.100637, 72_887.810078, 2.332775654, 127_163.193958),
        (30_000.0, 2_971.067773, 72_887.810078, 24.53253027, 129_730.250732),
        (50_000.0, 282.516092, 72_887.810078, 257.9952514, 129_974.349791),
    ];
    for (h, pa, pe, ratio, thrust) in rows {
        let pa_calc = pressure_at_altitude(101_325.0, 8500.0, 200_000.0, h);
        close(pa_calc, pa, 1e-3);
        let op = operating_point(&spec, 1.0, pa_calc, STANDARD_GRAVITY);
        close(op.exit_pressure_pa, pe, 1e-3);
        close(op.exit_pressure_pa / op.ambient_pressure_pa, ratio, 1e-6);
        close(op.thrust_n, thrust, 1e-2);
        close(op.mass_flow_kg_s, 45.71141644, 1e-6);
        close(op.exit_velocity_m_s, 2699.158712, 1e-4);
        close(op.chamber_pressure_pa, 4_320_826.0, 1e-6);
    }
    let vac = operating_point(&spec, 1.0, 0.0, STANDARD_GRAVITY);
    close(vac.thrust_n, 130_000.0, 1e-6);
    close(vac.exit_pressure_pa, 72_887.810078, 1e-3);
    assert!(vac.thrust_n > rows[4].4 && rows[4].4 > rows[3].4);
    // Design altitude is where ambient pressure equals exit pressure.
    let design_h = -8500.0 * (vac.exit_pressure_pa / 101_325.0).ln();
    close(design_h, 2799.999975, 1e-3);
    close(spec.design_altitude_m, design_h, 0.01);
    // Flow conservation: F_vac = mdot * ve + pe * Ae.
    let ae = std::f64::consts::PI * 0.17 * 0.17;
    close(vac.mass_flow_kg_s * vac.exit_velocity_m_s + vac.exit_pressure_pa * ae, 130_000.0, 1e-3);
    // Partial throttle scales chamber pressure / flow linearly; zero throttle gives zero thrust.
    let half = operating_point(&spec, 0.5, 101_325.0, STANDARD_GRAVITY);
    close(half.chamber_pressure_pa, vac.chamber_pressure_pa * 0.5, 1e-3);
    close(half.mass_flow_kg_s, vac.mass_flow_kg_s * 0.5, 1e-6);
    let zero = operating_point(&spec, 0.0, 101_325.0, STANDARD_GRAVITY);
    close(zero.thrust_n, 0.0, 1e-12);
}

#[test]
fn stage_plan_state_machine_events_and_chute_drag() {
    let mut sim = bench_sim();
    step(&mut sim, 5);
    let pre = derived(&mut sim, 1);
    // v3 rigid-body ground: prelaunch craft is held by the launch clamp, not a fake "landed".
    assert_eq!(pre["landed"], false);
    assert_eq!(pre["launch_clamp"], true);
    assert_eq!(pre["ground_contact"], true);
    let pre_events = sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap();
    for ev in pre_events["events"].as_array().unwrap() {
        let k = ev["kind"].as_str().unwrap_or("");
        assert!(
            k != "GroundContact" && k != "GroundImpact" && k != "Landed",
            "pad clamp must not emit fake contact/impact/landed events, got {k}"
        );
    }
    input(&mut sim, 1, Some(1.0), None, None, None).unwrap();
    // Engines are gated by the stage plan: throttle alone produces nothing before stage 0.
    step(&mut sim, 5);
    let gated = derived(&mut sim, 1);
    close(gated["thrust_n"].as_f64().unwrap(), 0.0, 1e-9);
    assert_eq!(gated["engines"][0]["active"], false);

    let a0 = send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    assert_eq!(a0["changed"], true);
    assert_eq!(a0["completed"], false);
    assert_eq!(a0["current_stage"], 0);
    assert_eq!(a0["next_stage"], 1);
    assert_eq!(a0["skipped_actions"], 0);
    step(&mut sim, 20);
    let d0 = derived(&mut sim, 1);
    assert_eq!(d0["current_stage"], 0);
    assert_eq!(d0["next_stage"], 1);
    assert_eq!(d0["engines"][0]["active"], true);
    assert!(d0["engines"][0]["thrust_n"].as_f64().unwrap() > 100_000.0);

    let events = sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap();
    let evs = events["events"].as_array().unwrap();
    let has = |kind: &str, uid: Option<u64>| {
        evs.iter().any(|e| {
            e["kind"] == kind
                && uid.map(|u| e["data"]["uid"] == u).unwrap_or(true)
        })
    };
    assert!(has("StageActivated", None), "StageActivated event emitted");
    assert!(has("EngineIgnition", Some(3)), "EngineIgnition event carries uid 3");
    let st_ev = evs.iter().find(|e| e["kind"] == "StageActivated").unwrap();
    assert_eq!(st_ev["data"]["stage"], 0);
    assert_eq!(st_ev["data"]["name"], "第一级");
    assert_eq!(st_ev["data"]["actions"][0]["type"], "ignite_engines");
    let ig_ev = evs.iter().find(|e| e["kind"] == "EngineIgnition").unwrap();
    assert_eq!(ig_ev["data"]["uid"], 3);

    // Fly upward for 120 ticks without activating stage 1 yet.
    step(&mut sim, 120);
    let flying = derived(&mut sim, 1);
    assert!(flying["altitude_m"].as_f64().unwrap() > 20.0);
    assert_eq!(flying["landed"], false);

    // Activate stage 1 while the engine is still producing thrust: shutdown is immediate and
    // emits EngineCutoff (reason stage_shutdown), deploys the parachute, completes the plan.
    let a1 = send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    assert_eq!(a1["changed"], true);
    assert_eq!(a1["completed"], true);
    assert_eq!(a1["current_stage"], 1);
    assert!(a1["next_stage"].is_null());
    let d1 = derived(&mut sim, 1);
    assert_eq!(d1["current_stage"], 1);
    assert!(d1["next_stage"].is_null());
    assert_eq!(d1["engines"][0]["active"], false);
    close(d1["thrust_n"].as_f64().unwrap(), 0.0, 1e-9);
    assert_eq!(d1["parachutes"][0]["deployed"], true);
    let v_cut = d1["vertical_speed_m_s"].as_f64().unwrap();

    let evs = sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap();
    let evs = evs["events"].as_array().unwrap();
    let cutoff = evs
        .iter()
        .find(|e| e["kind"] == "EngineCutoff" && e["data"]["uid"] == 3)
        .expect("EngineCutoff emitted on stage shutdown");
    assert_eq!(cutoff["data"]["reason"], "stage_shutdown");
    let chute_ev = evs
        .iter()
        .find(|e| e["kind"] == "ParachuteDeployed")
        .expect("ParachuteDeployed emitted");
    assert_eq!(chute_ev["data"]["uid"], 1);
    close(chute_ev["data"]["canopy_area_m2"].as_f64().unwrap(), 60.0, 1e-9);
    assert!(evs.iter().any(|e| e["kind"] == "StageActivated" && e["data"]["stage"] == 1));
    assert!(evs.iter().any(|e| e["kind"] == "StagePlanCompleted"));

    // Idempotent repeat call: no state change, no duplicate events.
    let n_events_before = evs.len();
    let again = send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    assert_eq!(again["changed"], false);
    assert_eq!(again["completed"], true);
    assert_eq!(again["current_stage"], 1);
    let evs2 = sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap();
    assert_eq!(evs2["events"].as_array().unwrap().len(), n_events_before);

    // Parachute drag: after 1 s of descent vertical speed is clearly lower than at cutoff.
    step(&mut sim, 20);
    let desc = derived(&mut sim, 1);
    let v_after = desc["vertical_speed_m_s"].as_f64().unwrap();
    assert!(v_after < v_cut * 0.9, "parachute drag must reduce descent speed: {v_after} vs {v_cut}");
    let sp = sim.query("test", Query::StagePlan { entity: 1 }).unwrap();
    assert_eq!(sp["completed"], true);
    assert!(sp["next_stage"].is_null());
}

#[test]
fn stage_plan_jettison_is_skipped_with_explicit_event() {
    let mut val = bench_value();
    val["entities"][0]["stage_plan"][1]["actions"]
        .as_array_mut()
        .unwrap()
        .push(json!({"type": "jettison", "parts": [3], "label": "抛离 发动机"}));
    let scenario: Scenario = serde_json::from_value(val).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();
    step(&mut sim, 5);
    input(&mut sim, 1, Some(0.0), None, None, None).unwrap();
    send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    let res = send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    assert_eq!(res["changed"], true);
    assert_eq!(res["skipped_actions"], 1);
    assert_eq!(res["completed"], true);
    // No physical separation: the engine part is still present and the entity is intact.
    assert_eq!(sim.world.state.entities.len(), 1);
    let ca = sim.query("test", Query::CraftAnalysis { entity: 1 }).unwrap();
    assert_eq!(ca["parts"].as_array().unwrap().len(), 5);
    let evs = sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap();
    let evs = evs["events"].as_array().unwrap();
    let skipped = evs
        .iter()
        .find(|e| e["kind"] == "StageActionSkipped")
        .expect("skipped event");
    assert_eq!(skipped["data"]["action"], "jettison");
    assert_eq!(skipped["data"]["stage"], 1);
    assert!(evs.iter().any(|e| e["kind"] == "StagePlanCompleted"));
}

#[test]
fn legacy_scenario_keeps_old_behaviour_and_clear_errors() {
    let scenario: Scenario = serde_json::from_str(LEGACY_SCENARIO).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();
    let id = *sim.world.state.entities.keys().next().unwrap();
    assert!(sim.world.state.get(id).unwrap().flight_control.is_none());
    let err = send(
        &mut sim,
        Command::SetAttitudeTarget {
            entity: id,
            frame: None,
            azimuth_deg: 30.0,
            elevation_deg: 60.0,
            roll_deg: None,
        },
    )
    .unwrap_err();
    assert!(err.contains("not enabled"), "clear error: {err}");
    let res = send(&mut sim, Command::ActivateNextStage { entity: id }).unwrap();
    assert_eq!(res["changed"], false);
    assert_eq!(res["completed"], true);
    assert!(res["message"].as_str().unwrap().contains("legacy"));
    let d = derived(&mut sim, id);
    assert_eq!(d["current_stage"], -1);
    assert!(d["next_stage"].is_null());
    assert!(d["attitude_target"].is_null());
    assert!(d["attitude_error_deg"].is_null());
    assert!(d["actuators"].is_null());
    assert_eq!(d["engines"].as_array().unwrap().len(), 1);
    // Legacy single engine runtime can be keyed by its assembly part uid (or 0 without assembly).
    assert!(d["engines"][0]["uid"].is_u64());
    assert_eq!(d["engines"][0]["propellant_kind"], "other");
    close(d["engines"][0]["area_ratio"].as_f64().unwrap(), 0.0, 1e-12);
    assert!(d["parachutes"].as_array().unwrap().is_empty());
    let ca = sim.query("test", Query::CraftAnalysis { entity: id }).unwrap();
    close(ca["total_thrust_vac_n"].as_f64().unwrap(), ca["total_thrust_sl_n"].as_f64().unwrap(), 1e-6);
    assert_eq!(ca["stages"].as_array().unwrap().len(), 1);
    assert_eq!(ca["stages"][0]["name"], "默认级");
    // Legacy engine still follows old linear thrust behavior (no stage gate).
    input(&mut sim, id, Some(0.5), None, None, None).unwrap();
    step(&mut sim, 2);
    let ca2 = sim.query("test", Query::CraftAnalysis { entity: id }).unwrap();
    assert_eq!(ca2["parts"].as_array().unwrap().len(), ca["parts"].as_array().unwrap().len());
}

fn two_engine_value() -> Value {
    let mut val = bench_value();
    // Remove stage gating so throttle drives both engines directly for propulsion tests.
    val["entities"][0].as_object_mut().unwrap().remove("stage_plan");
    let parts = val["entities"][0]["parts"].as_array_mut().unwrap();
    parts.push(json!({
        "def": "engine_chem_m2",
        "pos": {"x": -0.8, "y": 0.0, "z": 4.270462},
        "fill": 0.0,
        "parent": 2
    }));
    // Offset the first engine symmetrically to +0.8 m in X.
    parts[3]["pos"]["x"] = json!(0.8);
    // Keep only atmosphere-less propulsion physics: no gravity/ground/aero/flight controller.
    val["domains"] = json!({
        "propulsion": {"g0": 9.80665, "step_ticks": 1}
    });
    val
}

#[test]
fn multi_engine_thrust_sum_resource_share_and_gimbal_torque() {
    let val = two_engine_value();
    let scenario: Scenario = serde_json::from_value(val).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();
    let mass0 = derived(&mut sim, 1)["mass_kg"].as_f64().unwrap();
    close(mass0, 8475.0 + 560.0, 1e-6); // two engines, full tank
    input(&mut sim, 1, Some(1.0), None, None, None).unwrap();
    step(&mut sim, 40); // 2 s: spool reaches steady state
    let d = derived(&mut sim, 1);
    let engs = d["engines"].as_array().unwrap();
    assert_eq!(engs.len(), 2);
    assert_eq!(engs[0]["uid"], 3);
    assert_eq!(engs[1]["uid"], 5);
    let mut sum_t = 0.0;
    let mut sum_m = 0.0;
    for e in engs {
        let t = e["thrust_n"].as_f64().unwrap();
        let m = e["mass_flow_kg_s"].as_f64().unwrap();
        assert!(t > 110_000.0 && t < 125_000.0, "engine thrust {t}");
        assert_eq!(e["active"], true);
        sum_t += t;
        sum_m += m;
    }
    close(d["thrust_n"].as_f64().unwrap(), sum_t, 1e-6);
    close(d["mass_flow_kg_s"].as_f64().unwrap(), sum_m, 1e-6);
    assert!(sum_t > 230_000.0, "two engines sum thrust: {sum_t}");
    close(sum_m, 2.0 * 45.71141644, 0.2);
    let m1 = d["mass_kg"].as_f64().unwrap();
    assert!(m1 < mass0 - 150.0, "shared propellant burned by both engines: {mass0} -> {m1}");
    // Both engines draw from the single tank; total resources stay consistent.
    let evs = sim.query("test", Query::Events { from_tick: None, to_tick: None, kind: None, entity: None }).unwrap();
    let igs: Vec<_> = evs["events"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|e| e["kind"] == "EngineIgnition")
        .collect();
    assert_eq!(igs.len(), 2, "one EngineIgnition per engine uid");
    assert!(igs.iter().any(|e| e["data"]["uid"] == 3));
    assert!(igs.iter().any(|e| e["data"]["uid"] == 5));

    // Gimbal torque: opposite deflections cancel, equal deflections double and match r x F.
    let inv_i = {
        let e = sim.world.state.get(1).unwrap();
        e.body.inv_inertia
    };
    let set_gimbals = |sim: &mut Simulation, p: f64| {
        for uid in [3u32, 5u32] {
            let e = sim.world.state.get_mut(1).unwrap();
            let st = e.engine_states.get_mut(&uid).unwrap();
            st.gimbal_pitch_deg = p;
            st.gimbal_yaw_deg = 0.0;
        }
    };
    set_gimbals(&mut sim, 0.0);
    step(&mut sim, 1);
    let w0 = sim.world.state.get(1).unwrap().body.ang_vel;
    set_gimbals(&mut sim, 5.0);
    {
        let e = sim.world.state.get_mut(1).unwrap();
        e.engine_states.get_mut(&3).unwrap().gimbal_pitch_deg = 5.0;
        e.engine_states.get_mut(&5).unwrap().gimbal_pitch_deg = -5.0;
        e.body.ang_vel = Vec3::ZERO;
    }
    step(&mut sim, 1);
    let w_cancel = sim.world.state.get(1).unwrap().body.ang_vel;
    // Pitch torques (-z*Fy) cancel, while the two opposite Fy forces at x = +/-0.8 form a yaw couple.
    assert!(
        w_cancel.x.abs() < 2e-3,
        "opposite gimbal deflections must cancel pitch torque, got {:?}",
        w_cancel.to_array()
    );
    assert!(
        w_cancel.z.abs() > 0.02,
        "offset opposite gimbals produce a yaw couple, got {:?}",
        w_cancel.to_array()
    );

    // Both engines +5 deg: pitch torque about body +X is negative (r_z * +Y force).
    set_gimbals(&mut sim, 5.0);
    {
        let e = sim.world.state.get_mut(1).unwrap();
        e.body.ang_vel = Vec3::ZERO;
    }
    step(&mut sim, 1);
    let d_after = derived(&mut sim, 1);
    let thrust_each: f64 = d_after["engines"]
        .as_array()
        .unwrap()
        .iter()
        .map(|x| x["thrust_n"].as_f64().unwrap())
        .sum::<f64>();
    let e = sim.world.state.get(1).unwrap();
    let w = e.body.ang_vel;
    assert!(w.x < -1e-3, "positive pitch gimbal must produce negative X torque: {:?}", w.to_array());
    let p = 5.0_f64.to_radians();
    let mz = e
        .assembly
        .as_ref()
        .unwrap()
        .parts
        .iter()
        .find(|x| x.uid == 3)
        .unwrap()
        .pos_local
        .z;
    // Two engines at symmetric x; sum torque about X = -2 * mount_z * (F_total/2) * sin(p).
    let expected_tau = -mz * thrust_each * p.sin();
    let dx: Vec3 = inv_i.mul_vec(Vec3::new(expected_tau, 0.0, 0.0)) * 0.05;
    assert!(w.z.abs() < 2e-3, "symmetric +5 gimbals cancel yaw torque: {:?}", w.to_array());
    close(w.x, dx.x, dx.x.abs() * 0.08 + 1e-4);
    let _ = w0;
}

#[test]
fn stage_plan_independent_engines_start_only_ignited_engine() {
    let mut val = two_engine_value();
    val["entities"][0]["stage_plan"] = json!([
        {"index": 0, "name": "一级", "actions": [{"type": "ignite_engines", "parts": [3], "label": "ignite 3"}]},
        {"index": 1, "name": "二级", "actions": [{"type": "ignite_engines", "parts": [5], "label": "ignite 5"}]}
    ]);
    let scenario: Scenario = serde_json::from_value(val).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();
    input(&mut sim, 1, Some(1.0), None, None, None).unwrap();
    step(&mut sim, 20);
    // Before any stage is activated both gated engines stay off.
    let pre = derived(&mut sim, 1);
    for e in pre["engines"].as_array().unwrap() {
        assert_eq!(e["active"], false);
        close(e["thrust_n"].as_f64().unwrap(), 0.0, 1e-9);
    }
    send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    step(&mut sim, 20);
    let d0 = derived(&mut sim, 1);
    let e0 = d0["engines"].as_array().unwrap();
    assert_eq!(e0[0]["active"], true);
    assert_eq!(e0[1]["active"], false);
    assert!(e0[0]["thrust_n"].as_f64().unwrap() > 100_000.0);
    close(e0[1]["thrust_n"].as_f64().unwrap(), 0.0, 1e-9);
    let a = send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    assert_eq!(a["skipped_actions"], 0);
    step(&mut sim, 20);
    let d1 = derived(&mut sim, 1);
    let e1 = d1["engines"].as_array().unwrap();
    assert_eq!(e1[1]["active"], true);
    assert!(e1[1]["thrust_n"].as_f64().unwrap() > 100_000.0);
    assert!(e1[0]["thrust_n"].as_f64().unwrap() > 100_000.0);
}

fn aero_scenario(engine_z_override: Option<f64>, rcs_torque: f64, allow_ground_rotation: bool) -> Scenario {
    let mut val = bench_value();
    // Only atmosphere + diagnostics-carrying flight_control (zero RCS, no thrust) remain.
    val["domains"] = json!({
        "atmosphere": {
            "body": "Earth", "rho0": 1.225, "scale_height": 8500.0, "top_altitude": 200000.0,
            "cd": 0.0, "cl": 0.0, "area": 1.0, "sea_level_pressure_pa": 101325.0,
            "aero_model": "full", "aero_damping_coeff": 0.55
        },
        "flight_control": {
            "enabled": true, "allow_ground_rotation": allow_ground_rotation,
            "natural_frequency_rad_s": 2.2, "damping_ratio": 0.9,
            "max_target_rate_deg_s": 15.0, "attitude_error_limit_deg": 30.0,
            "max_desired_angular_rate_deg_s": 45.0,
            "tvc_max_gimbal_angle_deg": 8.0, "tvc_max_gimbal_rate_deg_s": 20.0,
            "tvc_actuator_time_constant_s": 0.08, "tvc_min_thrust_fraction": 0.03,
            "rcs_torque_nm": {"x": rcs_torque, "y": rcs_torque, "z": rcs_torque},
            "rcs_response_time_s": 0.08, "step_ticks": 1
        }
    });
    val["frames"][0]["rotation_rate"] = json!(0.0);
    val["entities"][0].as_object_mut().unwrap().remove("stage_plan");
    if let Some(z) = engine_z_override {
        val["entities"][0]["parts"][3]["pos"]["z"] = json!(z);
    }
    serde_json::from_value(val).unwrap()
}

fn place_in_air(sim: &mut Simulation, altitude_m: f64, velocity_up: f64, tilt_x_deg: f64, omega_x: f64) {
    let base = Quat { w: std::f64::consts::FRAC_1_SQRT_2, x: 0.0, y: -std::f64::consts::FRAC_1_SQRT_2, z: 0.0 };
    let tilt = Quat::from_axis_angle(Vec3::X, tilt_x_deg.to_radians());
    let e = sim.world.state.get_mut(1).unwrap();
    e.body.pos = Vec3::new(6_371_000.0 + altitude_m, 0.0, 0.0);
    e.body.vel = Vec3::new(velocity_up, 0.0, 0.0);
    e.body.attitude = base.mul(tilt);
    e.body.ang_vel = Vec3::new(omega_x, 0.0, 0.0);
    e.landed = false;
}

#[test]
fn full_aero_cp_restoring_and_destabilizing_moments_and_damping() {
    // Stable default rocket: CP behind COM; nose tilted east into wind yields restoring -X moment.
    let scenario = aero_scenario(None, 0.0, false);
    let mut sim = Simulation::new(&scenario).unwrap();
    place_in_air(&mut sim, 5000.0, 200.0, 10.0, 0.0);
    step(&mut sim, 1);
    let e = sim.world.state.get(1).unwrap();
    let fc = e.flight_control.as_ref().unwrap();
    assert!(fc.center_of_pressure_z_m > 0.0, "stable CP behind COM: {}", fc.center_of_pressure_z_m);
    assert!(fc.aero_torque_nm.x < -1000.0, "restoring pitch torque: {:?}", fc.aero_torque_nm.to_array());
    assert!(e.body.ang_vel.x < 0.0, "nose rotates back toward relative wind");
    assert!(fc.angle_of_attack_deg.abs() > 5.0);
    let cp_stable = fc.center_of_pressure_z_m;
    let aero_tau_stable = fc.aero_torque_nm.x;

    // Damping scales with dynamic pressure: same omega at sea-level gives negative damping torque.
    let scenario = aero_scenario(None, 0.0, false);
    let mut sim = Simulation::new(&scenario).unwrap();
    place_in_air(&mut sim, 5000.0, 100.0, 0.0, 0.3);
    step(&mut sim, 1);
    let e = sim.world.state.get(1).unwrap();
    let fc = e.flight_control.as_ref().unwrap();
    assert!(fc.aero_torque_nm.x < 0.0, "damping opposes omega: {:?}", fc.aero_torque_nm.to_array());
    let w_low = e.body.ang_vel.x;
    assert!(w_low < 0.3, "dynamic-pressure damping reduces omega: {w_low}");
    let damp_low = fc.aero_torque_nm.x;

    // Near vacuum (above top_altitude) density and aero torque vanish.
    let scenario = aero_scenario(None, 0.0, false);
    let mut sim = Simulation::new(&scenario).unwrap();
    place_in_air(&mut sim, 250_000.0, 100.0, 0.0, 0.3);
    step(&mut sim, 1);
    let e = sim.world.state.get(1).unwrap();
    let fc = e.flight_control.as_ref().unwrap();
    close(fc.aero_torque_nm.x, 0.0, 1e-9);
    close(e.body.ang_vel.x, 0.3, 1e-9);

    // Higher altitude (lower q) gives smaller damping torque magnitude at same angular rate.
    let scenario = aero_scenario(None, 0.0, false);
    let mut sim = Simulation::new(&scenario).unwrap();
    place_in_air(&mut sim, 20_000.0, 100.0, 0.0, 0.3);
    step(&mut sim, 1);
    let damp_high = sim
        .world
        .state
        .get(1)
        .unwrap()
        .flight_control
        .as_ref()
        .unwrap()
        .aero_torque_nm
        .x;
    assert!(damp_low < 0.0 && damp_high < 0.0);
    assert!(damp_low.abs() > damp_high.abs() * 2.0, "damping falls with density: {damp_low} vs {damp_high}");

    // Moving the heavy engine forward makes CP ahead of COM: same tilt gives destabilizing +X torque.
    let scenario = aero_scenario(Some(-6.0), 0.0, false);
    let mut sim = Simulation::new(&scenario).unwrap();
    place_in_air(&mut sim, 5000.0, 200.0, 10.0, 0.0);
    step(&mut sim, 1);
    let e = sim.world.state.get(1).unwrap();
    let fc = e.flight_control.as_ref().unwrap();
    assert!(
        fc.center_of_pressure_z_m < fc.center_of_pressure_z_m.min(0.0) + 1e-9,
        "CP ahead of COM: {}",
        fc.center_of_pressure_z_m
    );
    assert!(fc.center_of_pressure_z_m < 0.0, "CP ahead of COM: {}", fc.center_of_pressure_z_m);
    assert!(fc.aero_torque_nm.x > 1000.0, "destabilizing pitch torque: {:?}", fc.aero_torque_nm.to_array());
    assert!(e.body.ang_vel.x > 0.0, "unstable rocket diverges away from relative wind");
    let _ = (cp_stable, aero_tau_stable);
}

#[test]
fn flight_control_ground_lock_keyboard_targets_and_validation() {
    // On the pad with engines off and ground lock enabled: target updates but attitude does not move.
    let mut sim = bench_sim();
    step(&mut sim, 5);
    let a = send(
        &mut sim,
        Command::SetAttitudeTarget {
            entity: 1,
            frame: Some("local_enu".to_string()),
            azimuth_deg: 90.0,
            elevation_deg: 45.0,
            roll_deg: Some(15.0),
        },
    )
    .unwrap();
    assert_eq!(a["target"]["azimuth_deg"], 90.0);
    assert_eq!(a["target"]["elevation_deg"], 45.0);
    assert_eq!(a["target"]["roll_deg"], 15.0);
    let q0 = sim.world.state.get(1).unwrap().body.attitude;
    step(&mut sim, 20);
    let q1 = sim.world.state.get(1).unwrap().body.attitude;
    assert!((q0.w - q1.w).abs() + (q0.x - q1.x).abs() + (q0.y - q1.y).abs() + (q0.z - q1.z).abs() < 1e-9);
    close(sim.world.state.get(1).unwrap().body.ang_vel.norm(), 0.0, 1e-12);
    let d = derived(&mut sim, 1);
    assert_eq!(d["attitude_target"]["azimuth_deg"], 90.0);
    assert!(d["attitude_error_deg"].as_f64().unwrap() > 20.0);

    // Keyboard pitch+roll changes the target at max_target_rate_deg_s; releasing holds it.
    let mut sim = bench_sim();
    step(&mut sim, 5);
    input(&mut sim, 1, Some(0.0), Some(0.5), None, Some(0.0)).unwrap();
    step(&mut sim, 20); // 1 s: 7.5 deg pitch toward East (around body +X)
    let d = derived(&mut sim, 1);
    close(d["attitude_target"]["azimuth_deg"].as_f64().unwrap(), 90.0, 0.5);
    close(d["attitude_target"]["elevation_deg"].as_f64().unwrap(), 82.5, 0.15);
    close(d["attitude_target"]["roll_deg"].as_f64().unwrap(), 0.0, 0.05);
    let held = d["attitude_target"].clone();
    input(&mut sim, 1, Some(0.0), Some(0.0), None, Some(0.0)).unwrap();
    step(&mut sim, 20);
    let d2 = derived(&mut sim, 1);
    close(d2["attitude_target"]["elevation_deg"].as_f64().unwrap(), held["elevation_deg"].as_f64().unwrap(), 1e-9);
    close(d2["attitude_target"]["roll_deg"].as_f64().unwrap(), held["roll_deg"].as_f64().unwrap(), 1e-9);

    // Fresh sim: yaw stick rotates about body +Y; from zenith the nose tilts toward South (az 180).
    let mut sim = bench_sim();
    step(&mut sim, 5);
    input(&mut sim, 1, Some(0.0), None, Some(0.5), None).unwrap();
    step(&mut sim, 20);
    let d3 = derived(&mut sim, 1);
    close(d3["attitude_target"]["azimuth_deg"].as_f64().unwrap(), 180.0, 1.0);
    close(d3["attitude_target"]["elevation_deg"].as_f64().unwrap(), 82.5, 0.15);

    // Fresh sim: roll stick rotates about body +Z only, keeping zenith direction.
    let mut sim = bench_sim();
    step(&mut sim, 5);
    input(&mut sim, 1, Some(0.0), None, None, Some(0.3)).unwrap();
    step(&mut sim, 20);
    let d_roll = derived(&mut sim, 1);
    close(d_roll["attitude_target"]["roll_deg"].as_f64().unwrap(), 4.5, 0.05);
    // Roll decomposition unwraps continuously across +/-180 deg.
    let q_wrap = target_quat_from_az_el_roll(0.0, 60.0, -179.0);
    let (_, _, r_unwrapped) = decompose_target_quat(q_wrap, 179.0);
    close(r_unwrapped, 181.0, 0.01);

    // Target validation: elevation limited to [-90, 90], frame only local_enu.
    let err = send(
        &mut sim,
        Command::SetAttitudeTarget { entity: 1, frame: None, azimuth_deg: 0.0, elevation_deg: 91.0, roll_deg: None },
    )
    .unwrap_err();
    assert!(err.contains("elevation"), "elevation error: {err}");
    let err = send(
        &mut sim,
        Command::SetAttitudeTarget { entity: 1, frame: Some("body".to_string()), azimuth_deg: 0.0, elevation_deg: 0.0, roll_deg: None },
    )
    .unwrap_err();
    assert!(err.contains("local_enu"), "frame error: {err}");
    // Roll omitted keeps current roll; explicit out-of-range roll is rejected.
    let a = send(
        &mut sim,
        Command::SetAttitudeTarget { entity: 1, frame: None, azimuth_deg: -30.0, elevation_deg: 60.0, roll_deg: None },
    )
    .unwrap();
    close(a["target"]["azimuth_deg"].as_f64().unwrap(), 330.0, 1e-9);
    close(a["target"]["roll_deg"].as_f64().unwrap(), d_roll["attitude_target"]["roll_deg"].as_f64().unwrap(), 1e-9);
    assert!(send(
        &mut sim,
        Command::SetAttitudeTarget { entity: 1, frame: None, azimuth_deg: 0.0, elevation_deg: 60.0, roll_deg: Some(181.0) },
    )
    .is_err());

    // allow_ground_rotation=true lets RCS rotate on the pad (no thrust/TVC needed).
    let scenario = aero_scenario(None, 2000.0, true);
    let mut sim = Simulation::new(&scenario).unwrap();
    step(&mut sim, 5);
    send(
        &mut sim,
        Command::SetAttitudeTarget { entity: 1, frame: None, azimuth_deg: 90.0, elevation_deg: 60.0, roll_deg: Some(0.0) },
    )
    .unwrap();
    let before = derived(&mut sim, 1)["attitude_error_deg"].as_f64().unwrap();
    step(&mut sim, 40);
    let after = derived(&mut sim, 1)["attitude_error_deg"].as_f64().unwrap();
    assert!(after < before - 1.5, "allow_ground_rotation RCS turns: {before} -> {after}");
    assert!(sim.world.state.get(1).unwrap().body.ang_vel.norm() > 1e-3);
}

#[test]
fn flight_control_tracks_and_holds_target_with_tvc_and_rcs() {
    let mut sim = bench_sim();
    step(&mut sim, 5);
    input(&mut sim, 1, Some(1.0), None, None, None).unwrap();
    send(&mut sim, Command::ActivateNextStage { entity: 1 }).unwrap();
    let mut n = 0u64;
    loop {
        step(&mut sim, 20);
        n += 20;
        let d = derived(&mut sim, 1);
        if d["altitude_m"].as_f64().unwrap() >= 5000.0 || n > 4000 {
            break;
        }
    }
    let mut g_sat_ticks = 0usize;
    let mut r_sat_ticks = 0usize;
    let mut max_g = 0.0_f64;
    send(
        &mut sim,
        Command::SetAttitudeTarget { entity: 1, frame: Some("local_enu".to_string()), azimuth_deg: 90.0, elevation_deg: 60.0, roll_deg: Some(0.0) },
    )
    .unwrap();
    // Large step command: error limited to 30 deg; actuators may saturate transiently.
    let mut sat_checked = false;
    for i in 0..100 {
        step(&mut sim, 1);
        let e = sim.world.state.get(1).unwrap();
        let fc = e.flight_control.as_ref().unwrap();
        if fc.attitude_error_deg > 30.01 {
            panic!("attitude error limit not applied: {}", fc.attitude_error_deg);
        }
        if fc.gimbal_saturated {
            g_sat_ticks += 1;
        }
        if fc.rcs_saturated {
            r_sat_ticks += 1;
        }
        max_g = max_g.max(fc.gimbal_pitch_deg.abs()).max(fc.gimbal_yaw_deg.abs());
        if i == 99 {
            sat_checked = true;
        }
        assert!(fc.gimbal_pitch_deg.abs() <= 8.0 + 1e-6);
        assert!(fc.gimbal_yaw_deg.abs() <= 8.0 + 1e-6);
    }
    assert!(sat_checked);
    assert!(g_sat_ticks + r_sat_ticks > 0, "expected transient actuator saturation on 30 deg step");
    let _ = max_g;

    step(&mut sim, 500); // 25 s more
    let d = derived(&mut sim, 1);
    let err30 = d["attitude_error_deg"].as_f64().unwrap();
    assert!(err30 < 2.0, "attitude error converges after turn: {err30}");
    assert!(d["altitude_m"].as_f64().unwrap() > 6000.0);
    assert!(d["vertical_speed_m_s"].as_f64().unwrap() > 0.0);
    assert!(d["horizontal_speed_m_s"].as_f64().unwrap() > 100.0, "vehicle turned east");
    let t = &d["attitude_target"];
    close(t["azimuth_deg"].as_f64().unwrap(), 90.0, 1e-6);
    close(t["elevation_deg"].as_f64().unwrap(), 60.0, 1e-6);
    close(t["roll_deg"].as_f64().unwrap(), 0.0, 1e-6);
    let act = &d["actuators"];
    assert!(act["gimbal_pitch_deg"].as_f64().unwrap().abs() <= 8.0 + 1e-6);
    assert!(act["gimbal_saturated"].is_boolean());
    assert!(act["rcs_saturated"].is_boolean());

    // Hold test: keep running another 5 s; error stays bounded near target (integral trim).
    step(&mut sim, 100);
    let d2 = derived(&mut sim, 1);
    let err35 = d2["attitude_error_deg"].as_f64().unwrap();
    assert!(err35 < 3.0, "attitude target held: {err35}");
}