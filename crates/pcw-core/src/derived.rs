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
        "heat_flux_w_m2": world.diag.heat_flux.get(&id).copied().unwrap_or(0.0),
        "dynamic_pressure_pa": world.diag.dynamic_pressure.get(&id).copied().unwrap_or(0.0),
        "engine_active": engine_active,
        "thrust_n": thrust_n,
        "mass_flow_kg_s": mass_flow_kg_s,
        "thrust_to_weight": thrust_to_weight,
        "coordinate_time_s": coord,
        "proper_time_s": e.proper_time,
        "proper_time_rate": ratio,
        "orbital_elements": elements,
        "resources": e.resources,
        "control": e.control,
        "tags": e.tags,
    }))
}