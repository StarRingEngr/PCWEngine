//! Derived quantities (never stored as authoritative state): orbital elements, altitude, speed,
//! aero diagnostics, proper-time ratio.

use crate::math::Vec3;
use crate::state::EntityId;
use crate::world::World;
use serde_json::{json, Value};

pub fn orbital_elements(r: Vec3, v: Vec3, mu: f64) -> Value {
    let rmag = r.norm();
    let v2 = v.norm_sq();
    if rmag <= 0.0 || mu <= 0.0 {
        return Value::Null;
    }
    let h = r.cross(v);
    let h_mag = h.norm();
    let energy = 0.5 * v2 - mu / rmag;
    let e_vec = (r * (v2 - mu / rmag) - v * r.dot(v)) / mu;
    let ecc = e_vec.norm();
    let a = if energy.abs() > 1e-18 {
        -mu / (2.0 * energy)
    } else {
        f64::INFINITY
    };
    let inc = if h_mag > 0.0 {
        (h.z / h_mag).clamp(-1.0, 1.0).acos().to_degrees()
    } else {
        0.0
    };
    let raan = if h_mag > 1e-12 {
        let n = Vec3::new(-h.y, h.x, 0.0);
        let n_mag = n.norm();
        if n_mag > 1e-12 {
            let mut ang = (n.x / n_mag).clamp(-1.0, 1.0).acos();
            if n.y < 0.0 {
                ang = std::f64::consts::TAU - ang;
            }
            ang.to_degrees()
        } else {
            0.0
        }
    } else {
        0.0
    };
    let mut out = json!({
        "specific_energy_j_kg": energy,
        "specific_angular_momentum_m2_s": h_mag,
        "eccentricity": ecc,
        "semi_major_axis_m": if a.is_finite() { json!(a) } else { Value::Null },
        "inclination_deg": inc,
        "raan_deg": raan,
        "periapsis_radius_m": if ecc < 1.0 && a.is_finite() { json!(a * (1.0 - ecc)) } else { Value::Null },
        "apoapsis_radius_m": if ecc < 1.0 && a.is_finite() { json!(a * (1.0 + ecc)) } else { Value::Null },
        "period_s": if energy < 0.0 && a.is_finite() && a > 0.0 {
            json!(std::f64::consts::TAU * (a * a * a / mu).sqrt())
        } else {
            Value::Null
        },
    });
    if let Some(obj) = out.as_object_mut() {
        obj.insert("flight_path_angle_deg".to_string(), json!((r.dot(v) / (rmag * v.norm().max(1e-12))).clamp(-1.0, 1.0).asin().to_degrees()));
    }
    out
}

pub fn derived_for(world: &World, id: EntityId) -> Result<Value, String> {
    let e = world
        .state
        .get(id)
        .ok_or_else(|| format!("entity {id} does not exist"))?;
    let p = e.frame_pos();
    let v = e.body.vel;
    let (pr, pv) = world.root_state(e);
    let frame_name = world
        .frames
        .get(e.frame)
        .map(|n| n.name.clone())
        .unwrap_or_default();
    let speed = v.norm();
    let mut altitude: Option<f64> = None;
    let mut vertical_speed: Option<f64> = None;
    let mut horizontal_speed: Option<f64> = None;
    let mut elements = Value::Null;
    let mut central_name: Option<String> = None;
    if let Some(cid) = world.frames.central_body(e.frame) {
        if let Ok(cn) = world.frames.get(cid) {
            central_name = Some(cn.name.clone());
            let r = if cid == e.frame {
                p
            } else {
                p + world
                    .frames
                    .origin_in(e.frame, cid)
                    .map(|x| x.0)
                    .unwrap_or(Vec3::ZERO)
            };
            if cn.radius > 0.0 {
                altitude = Some(r.norm() - cn.radius);
            }
            let rmag = r.norm();
            if rmag > 0.0 {
                let radial = r / rmag;
                let v_rad = v.dot(radial);
                vertical_speed = Some(v_rad);
                horizontal_speed = Some((speed * speed - v_rad * v_rad).max(0.0).sqrt());
            }
            elements = orbital_elements(r, v, cn.mu);
        }
    }
    let coord = world.coord_time;
    let contact_radius = e
        .tags
        .get("contact_radius")
        .and_then(|s| s.parse::<f64>().ok())
        .filter(|v| v.is_finite())
        .unwrap_or(0.0);
    let clearance_m = altitude.map(|a| a - contact_radius);
    let ratio = if coord > 0.0 {
        e.proper_time / coord
    } else {
        1.0
    };
    let thrust_n = world.diag.thrust_n.get(&id).copied().unwrap_or(0.0);
    let mass_flow_kg_s = world.diag.mass_flow_kg_s.get(&id).copied().unwrap_or(0.0);
    let engine_active = world.diag.engine_active.get(&id).copied().unwrap_or(false);
    let ambient_pressure_pa = world.ambient_pressure(e);

    // Per-engine derived diagnostics (runtime values written by the propulsion step).
    let mut engines_json: Vec<Value> = Vec::new();
    let mut engine_list: Vec<(u32, Option<crate::domain::propulsion::EngineSpec>, Vec3, f64)> = Vec::new();
    if let Some(asm) = &e.assembly {
        for pe in &asm.parts {
            if let Some(spec) = &pe.engine {
                // Engine part center is the gimbal pivot (v2 physical convention); the nozzle
                // exit sits half a part length along +Z from that pivot.
                engine_list.push((pe.uid, Some(spec.clone()), pe.pos_local, pe.size.z.max(0.0) * 0.5));
            }
        }
    }
    if engine_list.is_empty() {
        engine_list.push((
            0,
            e.engine.clone(),
            e.engine_mount,
            0.0,
        ));
    }
    for (uid, spec, pivot_local, half_z) in &engine_list {
        let rt = e.engine_states.get(uid);
        let g0 = crate::domain::propulsion::STANDARD_GRAVITY;
        let (active, throttle, thrust, mdot, pc, pe, ve, gp, gy, gs) = match rt {
            Some(r) => {
                let active = if e.stage_plan.is_some() {
                    r.active
                } else {
                    r.producing_thrust
                };
                (
                    active,
                    r.last_throttle,
                    r.last_thrust_n,
                    r.last_mdot_kg_s,
                    r.last_chamber_pressure_pa,
                    r.last_exit_pressure_pa,
                    if r.last_exit_velocity_m_s > 0.0 {
                        r.last_exit_velocity_m_s
                    } else {
                        spec.as_ref()
                            .map(|s| {
                                if s.has_nozzle_model() {
                                    s.full_throttle_exit_velocity_m_s(g0)
                                } else {
                                    s.isp_vac * g0
                                }
                            })
                            .unwrap_or(0.0)
                    },
                    r.gimbal_pitch_deg,
                    r.gimbal_yaw_deg,
                    r.gimbal_saturated,
                )
            }
            None => {
                let ve = match spec {
                    Some(s) => {
                        if s.has_nozzle_model() {
                            s.full_throttle_exit_velocity_m_s(g0)
                        } else {
                            s.isp_vac * g0
                        }
                    }
                    None => 0.0,
                };
                (false, 0.0, 0.0, 0.0, 0.0, 0.0, ve, 0.0, 0.0, false)
            }
        };
        let (area_ratio, exit_radius, design_alt, propellant_kind) = match spec {
            Some(s) => (
                s.nozzle_area_ratio,
                s.nozzle_exit_radius_m,
                s.design_altitude_m,
                s.propellant_kind_label(),
            ),
            None => (0.0, 0.0, 0.0, "other".to_string()),
        };
        // Geometry fields report the zero-gimbal static pose whenever the engine is not
        // producing thrust (unignited / cutoff), matching UI rest-pose expectations.
        let geometry_gimbal = active && thrust > 0.0;
        let (geom_p, geom_y) = if geometry_gimbal { (gp, gy) } else { (0.0, 0.0) };
        let (thrust_dir_body, exhaust_dir_body, nozzle_exit_local_m) = match spec {
            Some(s) => {
                let d = crate::domain::propulsion::gimbal_dir(
                    s,
                    geom_p.to_radians(),
                    geom_y.to_radians(),
                );
                let exit = *pivot_local
                    + crate::domain::propulsion::gimbal_rotate_vec(
                        geom_p.to_radians(),
                        geom_y.to_radians(),
                        Vec3::new(0.0, 0.0, *half_z),
                    );
                (d, d * -1.0, exit)
            }
            None => {
                let d = crate::domain::propulsion::gimbal_rotate_vec(
                    geom_p.to_radians(),
                    geom_y.to_radians(),
                    Vec3::new(0.0, 0.0, -1.0),
                );
                let exit = *pivot_local
                    + crate::domain::propulsion::gimbal_rotate_vec(
                        geom_p.to_radians(),
                        geom_y.to_radians(),
                        Vec3::new(0.0, 0.0, *half_z),
                    );
                (d, d * -1.0, exit)
            }
        };
        engines_json.push(json!({
            "uid": uid,
            "active": active,
            "throttle": throttle,
            "thrust_n": thrust,
            "mass_flow_kg_s": mdot,
            "chamber_pressure_pa": pc,
            "exit_pressure_pa": pe,
            "ambient_pressure_pa": ambient_pressure_pa,
            "area_ratio": area_ratio,
            "exit_radius_m": exit_radius,
            "exit_velocity_m_s": ve,
            "design_altitude_m": design_alt,
            "propellant_kind": propellant_kind,
            "gimbal_pitch_deg": gp,
            "gimbal_yaw_deg": gy,
            "gimbal_saturated": gs,
            "gimbal_pivot_local_m": pivot_local.to_array(),
            "nozzle_exit_local_m": nozzle_exit_local_m.to_array(),
            "exhaust_dir_body": exhaust_dir_body.to_array(),
            "thrust_dir_body": thrust_dir_body.to_array(),
        }));
    }

    let mut parachutes_json: Vec<Value> = Vec::new();
    if let Some(asm) = &e.assembly {
        for pe in &asm.parts {
            if let Some(chute) = &pe.parachute {
                let deployed = e.parachute_deployed(pe.uid);
                let grounded = e.landed
                    || e.tag_bool("in_ground_contact", false)
                    || e.tag_bool("launch_clamp", false);
                parachutes_json.push(json!({
                    "uid": pe.uid,
                    "deployed": deployed,
                    "loaded": deployed && !grounded,
                    "canopy_area_m2": chute.canopy_area_m2,
                    "drag_coefficient": chute.drag_coefficient,
                }));
            }
        }
    }

    let (attitude_target, attitude_error_deg, actuators) = match &e.flight_control {
        Some(fc) => (
            serde_json::to_value(&fc.target).unwrap_or(Value::Null),
            json!(fc.attitude_error_deg),
            json!({
                "gimbal_pitch_deg": fc.gimbal_pitch_deg,
                "gimbal_yaw_deg": fc.gimbal_yaw_deg,
                "gimbal_saturated": fc.gimbal_saturated,
                "rcs_saturated": fc.rcs_saturated,
            }),
        ),
        None => (Value::Null, Value::Null, Value::Null),
    };
    let thrust_to_weight = if e.body.mass > 0.0 && e.body.mass.is_finite() {
        thrust_n / (e.body.mass * crate::domain::propulsion::STANDARD_GRAVITY)
    } else {
        0.0
    };
    Ok(json!({
        "entity": id,
        "name": e.name,
        "frame": e.frame,
        "frame_name": frame_name,
        "central_body": central_name,
        "position_frame_m": p.to_array(),
        "position_root_m": pr.to_array(),
        "velocity_frame_m_s": v.to_array(),
        "velocity_root_m_s": pv.to_array(),
        "speed_m_s": speed,
        "speed_over_c": speed / crate::physics::C,
        "mass_kg": e.body.mass,
        "altitude_m": altitude,
        "clearance_m": clearance_m,
        "vertical_speed_m_s": vertical_speed,
        "horizontal_speed_m_s": horizontal_speed,
        "landed": e.landed,
        "crashed": e.tag_bool("crashed", false),
        "structure_failed": e.tag_bool("structure_failed", false),
        "control_authority": !e.tag_bool("crashed", false) && !e.tag_bool("structure_failed", false),
        "ground_contact": world.diag.ground_contact_count.get(&id).copied().unwrap_or(0) > 0
            || e.tag_bool("in_ground_contact", false),
        "ground_contact_count": world.diag.ground_contact_count.get(&id).copied().unwrap_or(0),
        "ground_clearance_m": world.diag.ground_clearance_m.get(&id).copied(),
        "launch_clamp": e.tag_bool("launch_clamp", false),
        "heat_flux_w_m2": world.diag.heat_flux.get(&id).copied().unwrap_or(0.0),
        "dynamic_pressure_pa": world.diag.dynamic_pressure.get(&id).copied().unwrap_or(0.0),
        "engine_active": engine_active,
        "thrust_n": thrust_n,
        "mass_flow_kg_s": mass_flow_kg_s,
        "thrust_to_weight": thrust_to_weight,
        "current_stage": e.stage_runtime.current_stage,
        "next_stage": e.stage_runtime.next_stage,
        "ambient_pressure_pa": ambient_pressure_pa,
        "attitude_target": attitude_target,
        "attitude_error_deg": attitude_error_deg,
        "actuators": actuators,
        "engines": engines_json,
        "parachutes": parachutes_json,
        "coordinate_time_s": coord,
        "proper_time_s": e.proper_time,
        "proper_time_rate": ratio,
        "orbital_elements": elements,
        "resources": e.resources,
        "control": e.control,
        "tags": e.tags,
    }))
}