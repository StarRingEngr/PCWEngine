//! v3 gimbal/nozzle geometry + torque probe used for reports/core/flight_control.md.
//! Run: cargo run --release -p pcw-core --example v3_gimbal_probe

use pcw_core::command::{Command, Query};
use pcw_core::math::{Quat, Vec3};
use pcw_core::scenario::Scenario;
use pcw_core::{Simulation};
use serde_json::{json, Value};

fn v3(v: &Value) -> Vec3 {
    let a = v.as_array().unwrap();
    Vec3::new(a[0].as_f64().unwrap(), a[1].as_f64().unwrap(), a[2].as_f64().unwrap())
}

fn main() {
    let mut sc: Value = serde_json::from_str(include_str!("../../../scenarios/new_benchmark.scenario.json")).unwrap();
    let cr: f64 = sc["entities"][0]["tags"]["contact_radius"].as_str().unwrap().parse().unwrap();
    sc["entities"][0]["pos"] = json!({"x": 6_371_000.0 + cr + 2000.0, "y": 0.0, "z": 0.0});
    sc["entities"][0]["vel"] = json!({"x": 0.0, "y": 0.0, "z": 0.0});
    sc["domains"]["flight_control"]["enabled"] = json!(false);
    sc["domains"]["atmosphere"]["aero_model"] = json!("legacy");
    let scenario: Scenario = serde_json::from_value(sc).unwrap();
    let mut sim = Simulation::new(&scenario).unwrap();
    let exe = |sim: &mut Simulation, c: Command| sim.execute("probe", c).unwrap();
    exe(&mut sim, Command::Step { ticks: 5 });
    exe(&mut sim, Command::SendInput { entity: 1, throttle: Some(1.0), pitch: None, yaw: None, roll: None });
    exe(&mut sim, Command::ActivateNextStage { entity: 1 });
    exe(&mut sim, Command::Step { ticks: 40 });

    let pitch_deg = 5.0_f64;
    let yaw_deg = 0.0_f64;
    // Set a controlled constant gimbal and clear angular velocity before the measured tick.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let st = e.engine_states.get_mut(&3).unwrap();
        st.gimbal_pitch_deg = pitch_deg;
        st.gimbal_yaw_deg = yaw_deg;
        e.body.ang_vel = Vec3::ZERO;
    }
    let inv_i = sim.world.state.get(1).unwrap().body.inv_inertia;
    let inertia_diag = sim.world.state.get(1).unwrap().body.inertia.diagonal();
    let d0 = sim.query("probe", Query::Derived { entity: 1 }).unwrap();
    let e_before = d0["engines"][0].clone();
    let w0 = Vec3::ZERO;
    exe(&mut sim, Command::Step { ticks: 1 });
    let e_after = sim.world.state.get(1).unwrap();
    let w_after = e_after.body.ang_vel;
    let d1 = sim.query("probe", Query::Derived { entity: 1 }).unwrap();
    let eng = d1["engines"][0].clone();
    let pivot = v3(&eng["gimbal_pivot_local_m"]);
    let nozzle = v3(&eng["nozzle_exit_local_m"]);
    let thrust_dir = v3(&eng["thrust_dir_body"]);
    let exhaust_dir = v3(&eng["exhaust_dir_body"]);
    let thrust_n = eng["thrust_n"].as_f64().unwrap();
    let force = thrust_dir * thrust_n;
    let tau_theory = pivot.cross(force);
    let dw_theory = inv_i.mul_vec(tau_theory) * 0.05;
    let p = pitch_deg.to_radians();
    let y = yaw_deg.to_radians();
    let expected_nozzle = pivot + Quat::from_axis_angle(Vec3::X, p)
        .rotate_vec(Quat::from_axis_angle(Vec3::Y, y).rotate_vec(Vec3::Z * 1.45));
    let expected_thrust = Quat::from_axis_angle(Vec3::X, p)
        .rotate_vec(Quat::from_axis_angle(Vec3::Y, y).rotate_vec(Vec3::Z * -1.0));

    // Zero-thrust / unlit check: gimbal angle nonzero in runtime state but geometry must be static.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let st = e.engine_states.get_mut(&3).unwrap();
        st.gimbal_pitch_deg = pitch_deg;
        st.gimbal_yaw_deg = yaw_deg;
        e.body.ang_vel = Vec3::ZERO;
    }
    exe(&mut sim, Command::SendInput { entity: 1, throttle: Some(0.0), pitch: None, yaw: None, roll: None });
    exe(&mut sim, Command::Step { ticks: 40 });
    // Now engine is truly off (active=false, thrust=0): a held gimbal angle must produce
    // static geometry and zero torque.
    {
        let e = sim.world.state.get_mut(1).unwrap();
        let st = e.engine_states.get_mut(&3).unwrap();
        st.gimbal_pitch_deg = pitch_deg;
        st.gimbal_yaw_deg = yaw_deg;
        e.body.ang_vel = Vec3::ZERO;
    }
    exe(&mut sim, Command::Step { ticks: 1 });
    let d_off = sim.query("probe", Query::Derived { entity: 1 }).unwrap();
    let e_off = d_off["engines"][0].clone();
    let w_off = sim.world.state.get(1).unwrap().body.ang_vel;

    let out = json!({
        "flight_control_enabled": false,
        "pitch_deg": pitch_deg,
        "yaw_deg": yaw_deg,
        "dt_s": 0.05,
        "inertia_diag_kg_m2": inertia_diag.to_array(),
        "engine_before_tick": e_before,
        "engine_after_tick": eng,
        "pivot_local_m": pivot.to_array(),
        "nozzle_local_m": nozzle.to_array(),
        "expected_nozzle_local_m": expected_nozzle.to_array(),
        "nozzle_position_error_m": (nozzle - expected_nozzle).norm(),
        "thrust_dir_body": thrust_dir.to_array(),
        "expected_thrust_dir_body": expected_thrust.to_array(),
        "thrust_dir_error": (thrust_dir - expected_thrust).norm(),
        "exhaust_dir_body": exhaust_dir.to_array(),
        "exhaust_is_negative_thrust": (exhaust_dir + thrust_dir).norm(),
        "thrust_n": thrust_n,
        "force_body_n": force.to_array(),
        "tau_theory_nm": tau_theory.to_array(),
        "omega_before_rad_s": w0.to_array(),
        "omega_after_rad_s": w_after.to_array(),
        "delta_omega_sim_rad_s": (w_after - w0).to_array(),
        "delta_omega_theory_rad_s": dw_theory.to_array(),
        "delta_omega_abs_error_rad_s": ((w_after - w0) - dw_theory).norm(),
        "nozzle_length_m": (nozzle - pivot).norm(),
        "unlit": {
            "active": e_off["active"],
            "thrust_n": e_off["thrust_n"],
            "gimbal_pitch_deg_state": pitch_deg,
            "gimbal_pivot_local_m": e_off["gimbal_pivot_local_m"],
            "nozzle_exit_local_m": e_off["nozzle_exit_local_m"],
            "thrust_dir_body": e_off["thrust_dir_body"],
            "exhaust_dir_body": e_off["exhaust_dir_body"],
            "omega_after_1_tick_rad_s": w_off.to_array(),
        }
    });
    println!("{}", serde_json::to_string_pretty(&out).unwrap());
}