//! End-to-end automated coverage for the pre-render feature set:
//! every sample scenario, domain interactions, failure/event paths, snapshots and the
//! interactive command surface. Runs on CI (Windows + Linux) without any renderer.

use pcw_core::builder::PartPlacement;
use pcw_core::command::{Command, Query};
use pcw_core::domain::propulsion::{EngineKind, EngineSpec};
use pcw_core::event::kinds;
use pcw_core::math::Vec3;
use pcw_core::simulation::Simulation;
use pcw_core::state::{HistoryConfig, StateStore};
use pcw_verify::scenarios::{
    ground_rover_scenario, ocean_float_scenario, orbit_elliptic_scenario, reentry_thermal_scenario,
    rocket_assembly_scenario, rocket_burn_scenario, sample_scenarios, R_EARTH,
};
use serde_json::Value;

fn entity_pos(sim: &Simulation, id: u32) -> Vec3 {
    sim.world
        .state
        .get(id)
        .unwrap_or_else(|| panic!("entity {id} missing"))
        .frame_pos()
}

fn entity_mass(sim: &Simulation, id: u32) -> f64 {
    sim.world.state.get(id).unwrap().body.mass
}

fn event_counts(sim: &Simulation) -> std::collections::BTreeMap<String, usize> {
    let mut counts = std::collections::BTreeMap::new();
    for ev in &sim.world.events.events {
        *counts.entry(ev.kind.clone()).or_insert(0) += 1;
    }
    counts
}

fn engine_throttle(entity: u32, throttle: f64) -> Command {
    Command::SendInput {
        entity,
        throttle: Some(throttle),
        pitch: None,
        yaw: None,
        roll: None,
    }
}

/// Mirror of `pcw-headless` scripted scenario command timing: apply commands due at the
/// current tick before advancing one tick (the core library itself never auto-applies them).
fn advance_with_scenario_script(sim: &mut Simulation, total_ticks: u64) -> Result<u64, String> {
    let mut script = sim.scenario.commands.clone();
    script.sort_by_key(|c| c.tick);
    let target = sim.world.tick + total_ticks;
    let mut cursor = 0usize;
    let mut executed = 0u64;
    loop {
        let t = sim.world.tick;
        while cursor < script.len() && script[cursor].tick <= t {
            let c = &script[cursor];
            if c.tick < t {
                return Err(format!("missed scripted command at tick {}", c.tick));
            }
            sim.execute(&c.source, c.command.clone())?;
            cursor += 1;
        }
        if sim.world.tick >= target {
            break;
        }
        sim.step_one_tick()?;
        executed += 1;
    }
    Ok(executed)
}

/// All 10 exported scenarios load, advance without panic, stay finite and are deterministic.
/// Two independent runs (plus a JSON round-trip of the scenario) must produce identical hashes.
#[test]
fn all_sample_scenarios_run_deterministically_and_stay_finite() {
    for sc in sample_scenarios() {
        let ticks: u64 = if sc.dt_core <= 0.02 {
            500
        } else if sc.dt_core <= 0.1 {
            200
        } else {
            100
        };
        let mut a = Simulation::new(&sc).unwrap_or_else(|e| panic!("{}: {e}", sc.name));
        a.advance(ticks).unwrap_or_else(|e| panic!("{}: {e}", sc.name));
        assert!(!a.world.state.entities.is_empty());
        for ent in a.world.state.entities.values() {
            assert!(
                ent.frame_pos().is_finite() && ent.body.vel.is_finite(),
                "{}: non-finite kinematics on entity {}",
                sc.name,
                ent.id
            );
            assert!(
                ent.body.mass.is_finite() && ent.body.mass > 0.0,
                "{}: invalid mass on entity {}",
                sc.name,
                ent.id
            );
            let q = ent.body.attitude;
            assert!(
                [q.w, q.x, q.y, q.z].iter().all(|c| c.is_finite()),
                "{}: non-finite attitude on entity {}",
                sc.name,
                ent.id
            );
        }
        let hash_a = (a.state_hash(), a.events_hash());

        let mut b = Simulation::new(&sc).unwrap();
        b.advance(ticks).unwrap();
        assert_eq!(
            hash_a,
            (b.state_hash(), b.events_hash()),
            "{}: repeated runs diverged",
            sc.name
        );

        let json = serde_json::to_string(&sc).unwrap();
        let mut c = Simulation::from_json(&json).unwrap_or_else(|e| panic!("{}: {e}", sc.name));
        c.advance(ticks).unwrap();
        assert_eq!(
            hash_a,
            (c.state_hash(), c.events_hash()),
            "{}: JSON round-trip diverged",
            sc.name
        );
    }
}

/// Scenario validation must reject malformed configurations at load time, not mid-run.
#[test]
fn invalid_scenarios_fail_fast() {
    let mut sc = orbit_elliptic_scenario();
    sc.domains.insert(
        "orbit".to_string(),
        serde_json::json!({"integrator": "bogus"}),
    );
    let err = Simulation::new(&sc).err().expect("unknown integrator must fail");
    assert!(err.contains("unknown integrator"), "unexpected error: {err}");

    let mut sc = rocket_assembly_scenario();
    sc.entities[0].parts = Some(vec![PartPlacement::new(
        "no_such_part",
        Vec3::ZERO,
        1.0,
        None,
    )]);
    let err = Simulation::new(&sc).err().expect("unknown part must fail");
    assert!(!err.is_empty());
}

/// The core must not execute `scenario.commands` on its own (interactive owners run them),
/// but replaying the script through the command bus must ignite, lift off, cut off and coast.
#[test]
fn scripted_launch_requires_command_bus_and_reaches_coast() {
    let sc = rocket_assembly_scenario();
    // Without help, the vehicle sits on the pad for the whole 700 ticks.
    let mut idle = Simulation::new(&sc).unwrap();
    idle.advance(700).unwrap();
    let idle_h = entity_pos(&idle, 1).norm() - R_EARTH;
    assert!(idle_h < 5.0, "idle rocket lifted off unexpectedly: h={idle_h}");
    assert_eq!(entity_mass(&idle, 1), 3090.0);
    let idle_events = event_counts(&idle);
    assert!(!idle_events.contains_key(kinds::ENGINE_IGNITION));

    // Driving the scenario script through `execute` reproduces the headless run.
    let mut sim = Simulation::new(&sc).unwrap();
    let stepped = advance_with_scenario_script(&mut sim, 700).unwrap();
    assert_eq!(stepped, 700);
    assert_eq!(sim.world.tick, 700);
    let e = sim.world.state.get(1).unwrap();
    let altitude = e.frame_pos().norm() - R_EARTH;
    assert!(altitude > 200.0, "expected clear liftoff, altitude={altitude}");
    assert!(!e.landed, "rocket should be airborne");
    assert!(e.body.mass < 3090.0 - 100.0, "propellant not consumed: {}", e.body.mass);
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::ENGINE_IGNITION).copied(), Some(1));
    assert_eq!(events.get(kinds::ENGINE_CUTOFF).copied(), Some(1));
    // Throttle is applied at tick 0 before the first ground solve, so the stack leaves the
    // pad immediately and never registers a resting contact (no Liftoff event is expected).
    // Replaying the same script in a second fresh simulation reproduces the hash exactly.
    // (No hard-coded hash here: transcendental libm bits may differ across OSes, even though
    // behavior and within-platform determinism are identical.)
    let mut sim2 = Simulation::new(&sc).unwrap();
    advance_with_scenario_script(&mut sim2, 700).unwrap();
    assert_eq!(sim.state_hash(), sim2.state_hash());
    assert_eq!(sim.world.tick, sim2.world.tick);
}

/// Direct interactive throttle-up: ignition event, mass loss, liftoff, then cutoff on zero throttle.
#[test]
fn interactive_throttle_liftoff_and_cutoff() {
    let sc = rocket_assembly_scenario();
    let mut sim = Simulation::new(&sc).unwrap();
    sim.advance(10).unwrap();
    let rest_mass = entity_mass(&sim, 1);
    assert!(sim.world.state.get(1).unwrap().landed);

    sim.execute("test:pilot", engine_throttle(1, 1.0)).unwrap();
    sim.advance(120).unwrap(); // 6 s of thrust
    let e = sim.world.state.get(1).unwrap();
    let altitude = e.frame_pos().norm() - R_EARTH;
    assert!(altitude > 50.0, "altitude after 6 s burn = {altitude}");
    assert!(!e.landed);
    assert!(
        rest_mass - e.body.mass > 50.0,
        "propellant consumed = {}",
        rest_mass - e.body.mass
    );
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::ENGINE_IGNITION).copied(), Some(1));
    // Resting contact was established while idling, so leaving the pad emits Liftoff.
    assert_eq!(events.get(kinds::LIFTOFF).copied(), Some(1));
    assert_eq!(events.get(kinds::LANDED).copied(), Some(1));

    sim.execute("test:pilot", engine_throttle(1, 0.0)).unwrap();
    sim.advance(5).unwrap();
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::ENGINE_CUTOFF).copied(), Some(1));
    // Cutoff is not re-emitted while coasting.
    sim.advance(20).unwrap();
    assert_eq!(event_counts(&sim).get(kinds::ENGINE_CUTOFF).copied(), Some(1));
}

/// Boat dropped from 2 m above the water settles to the buoyancy equilibrium draft and
/// emits exactly one OceanEntry.
#[test]
fn ocean_float_reaches_buoyancy_equilibrium() {
    let mut sim = Simulation::new(&ocean_float_scenario()).unwrap();
    sim.advance(2000).unwrap(); // 20 s
    let h = entity_pos(&sim, 1).norm() - R_EARTH;
    assert!((0.45..1.15).contains(&h), "equilibrium height {h} outside expected band");
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::OCEAN_ENTRY).copied(), Some(1));
    assert!(!events.contains_key(kinds::OCEAN_EXIT));
}

/// Rover at 50 % throttle follows the spherical surface (tangent traction, no sinking / flying).
#[test]
fn ground_rover_drives_along_spherical_surface() {
    let mut sim = Simulation::new(&ground_rover_scenario()).unwrap();
    let p0 = entity_pos(&sim, 1);
    sim.advance(400).unwrap(); // 20 s
    let p1 = entity_pos(&sim, 1);
    let travelled = (p1 - p0).norm();
    assert!(
        (100.0..400.0).contains(&travelled),
        "rover travel over 20 s = {travelled} m"
    );
    let radius_error = (p1.norm() - R_EARTH).abs();
    assert!(radius_error < 1.0, "rover off surface by {radius_error} m");
    let events = event_counts(&sim);
    assert!(events.get(kinds::LANDED).copied().unwrap_or(0) >= 1);
    assert!(!events.contains_key(kinds::LIFTOFF));
    // Heading is tangential (+Z at the initial +X surface point), not radial.
    assert!(p1.z > 50.0, "rover did not move along tangent: {p1:?}");
}

/// Reentry heats the skin node, triggers the heating event once, then the thermal model
/// trips its one-shot overheat flag without re-emitting every tick.
#[test]
fn reentry_heating_drives_thermal_nodes_and_one_shot_overheat() {
    let mut sim = Simulation::new(&reentry_thermal_scenario()).unwrap();
    sim.advance(5000).unwrap(); // 100 s
    let states = sim.domain_states();
    let thermal = states.get("thermal").expect("thermal domain state");
    let node = &thermal["nodes"]["1"];
    assert!(node["skin_temp"].as_f64().unwrap() > 400.0, "skin did not heat: {node}");
    assert!(node["max_skin_temp"].as_f64().unwrap() > node["interior_temp"].as_f64().unwrap());
    assert_eq!(node["overheat"].as_bool(), Some(false));
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::ATMOSPHERIC_HEATING).copied(), Some(1));
    assert!(!events.contains_key(kinds::THERMAL_OVERHEAT));

    sim.advance(10000).unwrap(); // total 300 s
    let states = sim.domain_states();
    let node = &states["thermal"]["nodes"]["1"];
    assert!(node["max_skin_temp"].as_f64().unwrap() > 1200.0);
    assert_eq!(node["overheat"].as_bool(), Some(true));
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::THERMAL_OVERHEAT).copied(), Some(1));
}

/// Energy drift for RK4 / Verlet / DOPRI5 on the e=0.2 orbit over 20 000 s stays small, and
/// every integrator ends on the same orbit (bounded apogee/perigee radius).
#[test]
fn orbit_integrators_preserve_energy_and_agree() {
    let base = orbit_elliptic_scenario();
    let mu = pcw_verify::scenarios::MU_EARTH;
    let e0 = base.entities[0].clone();
    let energy = |p: Vec3, v: Vec3| 0.5 * v.norm_sq() - mu / p.norm();
    let initial_energy = energy(e0.pos, e0.vel);
    let initial_radius = e0.pos.norm();
    let mut final_positions = Vec::new();
    for integrator in ["rk4", "verlet", "dopri5"] {
        let mut sc = orbit_elliptic_scenario();
        sc.domains.insert(
            "orbit".to_string(),
            serde_json::json!({"integrator": integrator, "include_perturbations": false, "step_ticks": 1}),
        );
        let mut sim = Simulation::new(&sc).unwrap_or_else(|e| panic!("{integrator}: {e}"));
        sim.advance(2000).unwrap(); // 20 000 s
        let ent = sim.world.state.get(1).unwrap();
        let p = ent.frame_pos();
        let v = ent.body.vel;
        let drift = ((energy(p, v) - initial_energy) / initial_energy).abs();
        assert!(drift < 5.0e-4, "{integrator}: energy drift {drift}");
        // a = 8.75e6 m, e = 0.2 -> r in [7.0e6, 10.5e6] m
        assert!(
            p.norm() > 6.9e6 && p.norm() < 10.6e6,
            "{integrator}: radius {} out of orbit bounds",
            p.norm()
        );
        assert!(p.norm() > 0.0 && p.norm().is_finite());
        final_positions.push((integrator, p, initial_radius));
    }
    let rk4 = final_positions[0].1;
    for (name, p, _) in &final_positions[1..] {
        let rel = (*p - rk4).norm() / rk4.norm();
        assert!(rel < 1.0e-2, "{name} diverged from rk4 by {rel}");
    }
}

/// Constant-thrust burn in free space matches the ideal rocket equation and mass flow.
#[test]
fn rocket_burn_matches_ideal_rocket_equation() {
    let sc = rocket_burn_scenario();
    let mut sim = Simulation::new(&sc).unwrap();
    let mass0 = entity_mass(&sim, 1);
    sim.advance(2000).unwrap(); // 20 s at dt=0.01
    let e = sim.world.state.get(1).unwrap();
    let mass1 = e.body.mass;
    let g0 = 9.80665;
    let mdot = 60_000.0 / (345.0 * g0);
    let expected_mass = mass0 - mdot * 20.0;
    assert!(
        (mass1 - expected_mass).abs() < 1.0,
        "mass {mass1} vs expected {expected_mass}"
    );
    let expected_dv = 345.0 * g0 * (mass0 / mass1).ln();
    let dv = e.body.vel.norm();
    assert!(
        ((dv - expected_dv) / expected_dv).abs() < 1.0e-3,
        "dv {dv} vs {expected_dv}"
    );
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::ENGINE_IGNITION).copied(), Some(1));
    assert!(!events.contains_key(kinds::ENGINE_CUTOFF));
}

/// An over-thrust engine breaks the joints of the 4-part rocket on the first tick:
/// 1 primary + 3 debris entities, one breakup event with causal child separation events.
#[test]
fn structural_overload_breaks_assembly_into_causal_debris() {
    let mut sc = rocket_assembly_scenario();
    sc.name = "rocket_overload_breakup".to_string();
    sc.commands.clear();
    sc.entities[0].engine = Some(EngineSpec::chemical("Overload-M", 2_000_000.0, 345.0));
    let mut sim = Simulation::new(&sc).unwrap();
    assert_eq!(sim.world.state.entities.len(), 1);
    sim.execute("test:pilot", engine_throttle(1, 1.0)).unwrap();
    sim.advance(2).unwrap();
    assert_eq!(sim.world.state.entities.len(), 4, "expected 3 debris entities");
    let breakups = sim.world.events.query(None, None, Some(kinds::STRUCTURAL_BREAKUP), None);
    assert!(!breakups.is_empty());
    let separated = sim.world.events.query(None, None, Some(kinds::COMPONENT_SEPARATED), None);
    assert_eq!(separated.len(), 3);
    let root_id = breakups[0].id;
    for ev in &separated {
        assert_eq!(ev.causal_parent, Some(root_id));
        let chain = sim.world.events.causal_chain(ev.id);
        assert!(chain.iter().any(|c| c.id == root_id && c.kind == kinds::STRUCTURAL_BREAKUP));
    }
    // Every resulting component has positive mass and stays finite.
    for e in sim.world.state.entities.values() {
        assert!(e.body.mass > 0.0 && e.frame_pos().is_finite());
    }
}

/// FFRE is a reserved interface: throttle produces no thrust, no propellant use, and one
/// PropulsionNotDefined warning even when held open for many ticks.
#[test]
fn ffre_engine_is_reserved_and_emits_single_warning() {
    let mut sc = rocket_burn_scenario();
    sc.entities[0].engine = Some(EngineSpec {
        kind: EngineKind::Ffre,
        name: "FFRE-Reserved".to_string(),
        thrust_vac: 1.0e6,
        isp_vac: 1.0e5,
        propellant: "propellant".to_string(),
        power_draw_w: 0.0,
        power_resource: "power".to_string(),
        thrust_dir_body: Vec3::X,
        metadata: Default::default(),
        ..EngineSpec::default()
    });
    sc.entities[0].throttle = 1.0;
    let mut sim = Simulation::new(&sc).unwrap();
    sim.advance(50).unwrap();
    let e = sim.world.state.get(1).unwrap();
    assert_eq!(e.body.vel.norm(), 0.0, "FFRE must not produce thrust");
    assert_eq!(e.body.mass, 1000.0, "FFRE must not consume propellant");
    let events = event_counts(&sim);
    assert_eq!(events.get(kinds::PROPULSION_NOT_DEFINED).copied(), Some(1));
    assert!(!events.contains_key(kinds::ENGINE_IGNITION));
}

/// Full snapshot restore rewinds physics exactly; delta snapshots reconstruct the
/// authoritative state for a client store.
#[test]
fn snapshot_restore_and_delta_consistency() {
    let mut sc = rocket_assembly_scenario();
    let mut sim = Simulation::new(&sc).unwrap();
    sim.execute("test:pilot", engine_throttle(1, 1.0)).unwrap();
    sim.advance(30).unwrap();
    let snap_a = sim.full_snapshot();
    let hash_a = sim.state_hash();
    sim.advance(20).unwrap();
    let hash_b = sim.state_hash();
    assert_ne!(hash_a, hash_b);

    // Restore must reproduce the exact future from tick 30.
    sim.restore_snapshot(&snap_a).unwrap();
    assert_eq!(sim.world.tick, 30);
    assert_eq!(sim.state_hash(), hash_a);
    sim.advance(20).unwrap();
    assert_eq!(sim.world.tick, 50);
    assert_eq!(sim.state_hash(), hash_b);

    // Delta snapshot round-trip into a fresh client store.
    sc.history.enabled = false;
    let mut sim_d = Simulation::new(&sc).unwrap();
    let initial = sim_d.full_snapshot();
    let mut client_state = StateStore::new();
    client_state.entities = initial.entities.into_iter().map(|e| (e.id, e)).collect();
    let mut client_domains = initial.domain_states.clone();
    sim_d.execute("test:pilot", engine_throttle(1, 1.0)).unwrap();
    for _ in 0..5 {
        sim_d.step_one_tick().unwrap();
        let delta = sim_d.delta_snapshot();
        delta.apply_to(&mut client_state, &mut client_domains);
    }
    let server_state = sim_d.world.state.clone();
    assert_eq!(client_state.entities.len(), server_state.entities.len());
    for (id, ent) in &server_state.entities {
        assert_eq!(
            client_state.entities.get(id).map(|e| e.body.pos),
            Some(ent.body.pos),
            "delta store mismatch for entity {id}"
        );
    }
    assert_eq!(client_domains, sim_d.domain_states());
}

/// Sparse history retains only the latest `max_frames` captures at `interval_ticks`.
#[test]
fn sparse_history_ring_window() {
    let mut sc = rocket_assembly_scenario();
    sc.history = HistoryConfig {
        enabled: true,
        interval_ticks: 10,
        max_frames: 4,
    };
    let mut sim = Simulation::new(&sc).unwrap();
    sim.execute("test:pilot", engine_throttle(1, 1.0)).unwrap();
    sim.advance(50).unwrap();
    let hist = sim.query("test", Query::History { from_tick: 0, to_tick: 50 }).unwrap();
    assert_eq!(hist["enabled"], Value::Bool(true));
    assert_eq!(hist["interval_ticks"], 10);
    assert_eq!(hist["retained"], 4);
    let frames = hist["frames"].as_array().unwrap();
    let ticks: Vec<u64> = frames.iter().map(|f| f["tick"].as_u64().unwrap()).collect();
    assert_eq!(ticks, vec![20, 30, 40, 50]);
    // Query window filters by [from_tick, to_tick].
    let narrow = sim.query("test", Query::History { from_tick: 30, to_tick: 40 }).unwrap();
    let narrow_ticks: Vec<u64> = narrow["frames"]
        .as_array()
        .unwrap()
        .iter()
        .map(|f| f["tick"].as_u64().unwrap())
        .collect();
    assert_eq!(narrow_ticks, vec![30, 40]);
}

/// Scenario-level `scheduled` events fire at their tick through the command bus and the log
/// query filters by tick range / kind; event hashes change on emission.
#[test]
fn scheduled_events_and_event_queries_work() {
    let mut sc = rocket_burn_scenario();
    sc.entities[0].throttle = 0.0;
    let mut sim = Simulation::new(&sc).unwrap();
    sim.execute(
        "test:ops",
        Command::ScheduleEvent {
            tick: 7,
            kind: "TestMilestone".to_string(),
            message: "checkpoint".to_string(),
            data: serde_json::json!({"phase": 2}),
        },
    )
    .unwrap();
    sim.advance(5).unwrap();
    assert!(sim.world.events.query(None, None, Some("TestMilestone"), None).is_empty());
    sim.advance(5).unwrap();
    let evs = sim.world.events.query(None, None, Some("TestMilestone"), None);
    assert_eq!(evs.len(), 1);
    assert_eq!(evs[0].tick, 7);
    assert_eq!(evs[0].entity, None);
    assert_eq!(evs[0].data["scheduled"], Value::Bool(true));
    assert_eq!(evs[0].data["data"]["phase"], 2);
    let window = sim.world.events.query(Some(6), Some(7), None, None);
    assert!(window.iter().all(|e| (6..=7).contains(&e.tick)));
    assert!(window.iter().any(|e| e.kind == "TestMilestone"));
}

/// Sync authority state machine: server serialises inputs, client replicas match within the
/// snapshot cadence (headless verification of the multiplayer core before any networking).
#[test]
fn multiplayer_sync_replicas_converge() {
    let sc = rocket_burn_scenario();
    let mut server = pcw_core::sync::SyncServer::from_scenario(&sc).unwrap();
    let mut a = pcw_core::sync::SyncClient::new(1);
    let mut b = pcw_core::sync::SyncClient::new(2);
    // Welcome packets carry the full initial snapshot.
    let welcome_a = server.join(1, 0);
    a.apply_packet(&welcome_a);
    assert_eq!(welcome_a.kind, pcw_core::sync::PACKET_WELCOME_FULL);
    assert!(a.display_position(1, 0.5).is_some());
    let welcome_b = server.join(2, 0);
    b.apply_packet(&welcome_b);
    // Input submitted by client A changes the authoritative throttle at tick 5.
    let input = a.send_input(1, 5, Some(1.0), Some(0.0), Some(0.0), Some(0.0));
    server.submit_input(input).unwrap();
    // Stale sequence and late inputs are rejected or counted as dropped.
    let stale = a.send_input(1, 6, Some(0.2), None, None, None);
    let mut stale2 = stale.clone();
    stale2.seq = 1;
    assert!(server.submit_input(stale2).is_err());

    for _ in 0..30 {
        let pkt = server.step();
        a.apply_packet(&pkt);
        b.apply_packet(&pkt);
    }
    assert_eq!(server.inputs_applied, 1);
    assert_eq!(server.sim.world.tick, 30);
    let late = b.send_input(1, 2, Some(0.5), None, None, None);
    assert!(server.submit_input(late).is_err());
    assert_eq!(server.inputs_dropped_late, 1);
    assert!(pcw_core::sync::replicas_match(&server.sim.world, &a));
    assert!(pcw_core::sync::replicas_match(&server.sim.world, &b));
    let mass = server.sim.world.state.get(1).unwrap().body.mass;
    assert!(mass < 1000.0, "multiplayer throttle should burn propellant, mass={mass}");
    // Pausing broadcasts a paused packet and does not advance tick.
    server.set_paused(true);
    let paused = server.step();
    assert_eq!(paused.kind, pcw_core::sync::PACKET_PAUSED);
    assert_eq!(server.sim.world.tick, 30);
    // Reconnect resyncs client A with a full snapshot identical to the server.
    let reconnect = server.join(1, server.sim.world.tick);
    a.apply_packet(&reconnect);
    assert!(pcw_core::sync::replicas_match(&server.sim.world, &a));
    assert!(server.bytes_sent > 0);
}