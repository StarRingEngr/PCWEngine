//! Reproducible flight-control / aerodynamic probe used for reports/core/flight_control.md.
//! Run: cargo run --release -p pcw-core --example v2_probe

use pcw_core::command::Command;
use pcw_core::Simulation;
use serde_json::json;

fn main() {
    let mut sim = Simulation::from_file("scenarios/new_benchmark.scenario.json").expect("scenario");
    sim.execute("probe", Command::Step { ticks: 5 }).unwrap();
    sim.execute(
        "probe",
        Command::SendInput {
            entity: 1,
            throttle: Some(1.0),
            pitch: None,
            yaw: None,
            roll: None,
        },
    )
    .unwrap();
    sim.execute("probe", Command::ActivateNextStage { entity: 1 }).unwrap();
    let mut ticks = 5u64;
    loop {
        sim.execute("probe", Command::Step { ticks: 20 }).unwrap();
        ticks += 20;
        let d = sim.query("probe", pcw_core::command::Query::Derived { entity: 1 }).unwrap();
        if d["altitude_m"].as_f64().unwrap() >= 5000.0 || ticks > 4000 {
            break;
        }
    }
    {
        let d = sim.query("probe", pcw_core::command::Query::Derived { entity: 1 }).unwrap();
        let e = sim.world.state.get(1).unwrap();
        let fc = e.flight_control.as_ref().unwrap();
        println!(
            "TURN_START tick={} alt={:.1} mass={:.1} cp_z={:.3} inertia={:?} aero_tau={:?}",
            sim.world.tick,
            d["altitude_m"].as_f64().unwrap(),
            e.body.mass,
            fc.center_of_pressure_z_m,
            e.body.inertia.diagonal().to_array(),
            fc.aero_torque_nm.to_array()
        );
    }
    sim.execute(
        "probe",
        Command::SetAttitudeTarget {
            entity: 1,
            frame: Some("local_enu".to_string()),
            azimuth_deg: 90.0,
            elevation_deg: 60.0,
            roll_deg: Some(0.0),
        },
    )
    .unwrap();
    let mut g_sat = 0usize;
    let mut r_sat = 0usize;
    let mut max_g = 0.0_f64;
    let mut max_err = 0.0_f64;
    for sec in 1..=40 {
        for _ in 0..20 {
            sim.execute("probe", Command::Step { ticks: 1 }).unwrap();
            let e = sim.world.state.get(1).unwrap();
            let fc = e.flight_control.as_ref().unwrap();
            g_sat += usize::from(fc.gimbal_saturated);
            r_sat += usize::from(fc.rcs_saturated);
            max_g = max_g.max(fc.gimbal_pitch_deg.abs()).max(fc.gimbal_yaw_deg.abs());
            max_err = max_err.max(fc.attitude_error_deg);
        }
        let d = sim.query("probe", pcw_core::command::Query::Derived { entity: 1 }).unwrap();
        let e = sim.world.state.get(1).unwrap();
        let fc = e.flight_control.as_ref().unwrap();
        let (err_vec, _) = pcw_core::domain::flight_control::attitude_error_body(
            &sim.world,
            e,
            pcw_core::domain::flight_control::target_quat_from_state(&fc.target),
        );
        if sec == 1 || sec % 2 == 0 {
            println!(
                "T+{sec:02}s alt={:.0} vs={:.1} hs={:.1} err={:.2} errx={:.4} cp_z={:.3} aoa={:.2} beta={:.2} aero_tau=[{:.0},{:.0},{:.0}] g=[{:.2},{:.2}] tau_tvc=[{:.0},{:.0},{:.0}] rcs=[{:.0},{:.0},{:.0}] omega=[{:.3},{:.3},{:.3}]",
                d["altitude_m"].as_f64().unwrap(),
                d["vertical_speed_m_s"].as_f64().unwrap(),
                d["horizontal_speed_m_s"].as_f64().unwrap(),
                fc.attitude_error_deg,
                err_vec.x,
                fc.center_of_pressure_z_m,
                fc.angle_of_attack_deg,
                fc.sideslip_deg,
                fc.aero_torque_nm.x, fc.aero_torque_nm.y, fc.aero_torque_nm.z,
                fc.gimbal_pitch_deg, fc.gimbal_yaw_deg,
                fc.tvc_torque_nm.x, fc.tvc_torque_nm.y, fc.tvc_torque_nm.z,
                fc.rcs_torque_nm.x, fc.rcs_torque_nm.y, fc.rcs_torque_nm.z,
                e.body.ang_vel.x, e.body.ang_vel.y, e.body.ang_vel.z
            );
        }
    }
    println!("SUMMARY max_err={max_err:.2} max_g={max_g:.2} g_sat_ticks={g_sat} r_sat_ticks={r_sat}");
    // Keyboard stick target slew + hold.
    let before = sim.query("probe", pcw_core::command::Query::Derived { entity: 1 }).unwrap();
    sim.execute(
        "probe",
        Command::SendInput { entity: 1, throttle: Some(1.0), pitch: Some(0.5), yaw: None, roll: Some(0.3) },
    )
    .unwrap();
    sim.execute("probe", Command::Step { ticks: 20 }).unwrap();
    let during = sim.query("probe", pcw_core::command::Query::Derived { entity: 1 }).unwrap();
    sim.execute(
        "probe",
        Command::SendInput { entity: 1, throttle: Some(1.0), pitch: Some(0.0), yaw: None, roll: Some(0.0) },
    )
    .unwrap();
    sim.execute("probe", Command::Step { ticks: 20 }).unwrap();
    let after = sim.query("probe", pcw_core::command::Query::Derived { entity: 1 }).unwrap();
    println!(
        "STICK before={} during={} after={}",
        before["attitude_target"],
        during["attitude_target"],
        after["attitude_target"]
    );
    println!("{}", json!({"ok": true}));
}