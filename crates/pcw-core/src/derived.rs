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

    // v4 craft-local origin = root controller geometric center (legacy internal constant offset).
    let root_pos_legacy = e
        .assembly
        .as_ref()
        .and_then(|a| a.parts.iter().find(|p| p.parent_uid.is_none()).or_else(|| {
            a.parts.iter().find(|p| p.kind == "controller" || (p.category == "command" && p.name != "Crew Member"))
        }))
        .map(|p| p.pos_local)
        .unwrap_or(Vec3::ZERO);

    let craft_origin = e
        .assembly
        .as_ref()
        .map(|a| a.craft_origin_legacy)
        .unwrap_or(Vec3::ZERO);
    let com_local_m = crate::v4::legacy_to_v4(-root_pos_legacy + craft_origin);

    // Per-engine derived diagnostics (runtime values written by the propulsion step).
    let mut engines_json: Vec<Value> = Vec::new();
    let mut engine_list: Vec<(u32, Option<crate::domain::propulsion::EngineSpec>, Vec3, f64, Option<crate::v4::EngineGeometryInfo>)> = Vec::new();
    if let Some(asm) = &e.assembly {
        for pe in &asm.parts {
            if let Some(spec) = &pe.engine {
                let pivot = if pe.engine_geometry.is_some() {
                    pe.pos_local + pe.engine_pivot_offset
                } else {
                    pe.pos_local
                };
                let half_z = pe
                    .engine_geometry
                    .as_ref()
                    .map(|g| g.nozzle_length_m)
                    .unwrap_or(pe.size.z.max(0.0) * 0.5);
                engine_list.push((pe.uid, Some(spec.clone()), pivot, half_z, pe.engine_geometry.clone()));
            }
        }
    }
    if engine_list.is_empty() {
        engine_list.push((0, e.engine.clone(), e.engine_mount, 0.0, None));
    }
    for (uid, spec, pivot_local, half_z, eng_geom) in &engine_list {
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
        let (thrust_dir_body, exhaust_dir_body, nozzle_exit_legacy) = match spec {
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
        let pivot_v4 = // v4 craft-local (same frame as CraftAnalysis.parts[].position_local_m)
            crate::v4::legacy_to_v4(*pivot_local - root_pos_legacy + craft_origin);
        let exit_v4 = crate::v4::legacy_to_v4(nozzle_exit_legacy - root_pos_legacy + craft_origin);
        let thrust_v4 = crate::v4::legacy_to_v4(thrust_dir_body);
        let exhaust_v4 = thrust_v4 * -1.0;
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
            // v4 craft-local (+X right/east, +Y up/nose, +Z back/south, root controller origin)
            "gimbal_pivot_local_m": pivot_v4.to_array(),
            "nozzle_exit_local_m": exit_v4.to_array(),
            "thrust_dir_local": thrust_v4.to_array(),
            "exhaust_dir_local": exhaust_v4.to_array(),
            // legacy internal body aliases (for v3 consumers; new UI must read *_local above)
            "gimbal_pivot_legacy_m": pivot_local.to_array(),
            "nozzle_exit_legacy_m": nozzle_exit_legacy.to_array(),
            "exhaust_dir_body": exhaust_dir_body.to_array(),
            "thrust_dir_body": thrust_dir_body.to_array(),
            "nozzle_length_m": eng_geom.as_ref().map(|g| g.nozzle_length_m).unwrap_or(*half_z * 2.0),
            "divergence_efficiency": eng_geom.as_ref().map(|g| g.divergence_efficiency),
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
                "rcs_torque_body_nm": fc.rcs_torque_nm.to_array(),
                "tvc_torque_body_nm": fc.tvc_torque_nm.to_array(),
            }),
        ),
        None => (Value::Null, Value::Null, Value::Null),
    };
    let thrust_to_weight = if e.body.mass > 0.0 && e.body.mass.is_finite() {
        thrust_n / (e.body.mass * crate::domain::propulsion::STANDARD_GRAVITY)
    } else {
        0.0
    };
    let parts_json: Vec<Value> = e
        .assembly
        .as_ref()
        .map(|a| {
            a.parts
                .iter()
                .map(|p| {
                    json!({
                        "uid": p.uid,
                        "def": p.def,
                        "hp": p.hp,
                        "max_hp": p.max_hp,
                        "destroyed": p.destroyed,
                        "alive": !p.destroyed && p.hp > 0.0,
                    })
                })
                .collect()
        })
        .unwrap_or_default();
    let has_controller_model = e
        .assembly
        .as_ref()
        .map(|a| a.parts.iter().any(|p| p.kind == "controller" || (p.category == "command" && !p.def.contains("crew"))))
        .unwrap_or(false);
    let controller_alive = e
        .assembly
        .as_ref()
        .map(|a| {
            a.parts.iter().any(|p| {
                (p.kind == "controller" || (p.category == "command" && !p.def.contains("crew")))
                    && !p.destroyed
                    && p.hp > 0.0
            })
        })
        .unwrap_or(false);
    let is_v4_mvp_entity = e
        .assembly
        .as_ref()
        .map(|a| a.parts.iter().any(|p| p.mvp_visible))
        .unwrap_or(false);
    let control_authority = if is_v4_mvp_entity {
        controller_alive
    } else if has_controller_model {
        controller_alive
    } else {
        true
    };
    let q_v4 = crate::domain::flight_control::quat_body_to_enu(world, e);
    let q_att_v4 = crate::v4::attitude_legacy_to_v4(q_v4);
    // v5 unified assemblies[]: primary entry first (same world-frame conventions as Delivered
    // fields), then each lightweight free assembly.
    let primary_part_uids: Vec<u32> = if !e.craft_parts.is_empty() {
        let mut uids: Vec<u32> = e
            .craft_assembly_ids
            .iter()
            .filter(|(_, aid)| **aid == 0)
            .map(|(uid, _)| *uid)
            .collect();
        if uids.is_empty() {
            uids = e.craft_parts.iter().filter(|p| p.parent_uid.is_none()).map(|p| p.uid).collect();
        }
        uids.sort_unstable();
        uids
    } else {
        let mut uids: Vec<u32> = e
            .assembly
            .as_ref()
            .map(|a| a.parts.iter().map(|p| p.uid).collect())
            .unwrap_or_default();
        uids.sort_unstable();
        uids
    };
    let mut assemblies_json: Vec<Value> = vec![json!({
        "id": 0,
        "primary": true,
        "alive": e.alive,
        "part_uids": primary_part_uids,
        "mass_kg": e.body.mass,
        "position_frame_m": p.to_array(),
        "velocity_frame_m_s": v.to_array(),
        "attitude": [q_att_v4.w, q_att_v4.x, q_att_v4.y, q_att_v4.z],
        "min_altitude_m": clearance_m.or(altitude),
    })];
    for f in &e.free_assemblies {
        let min_alt = free_assembly_min_altitude(world, f);
        assemblies_json.push(json!({
            "id": f.id,
            "primary": false,
            "alive": f.alive,
            "part_uids": f.part_uids,
            "mass_kg": f.mass_kg,
            "position_frame_m": f.position_frame_m.to_array(),
            "velocity_frame_m_s": f.velocity_frame_m_s.to_array(),
            "attitude": [f.attitude.w, f.attitude.x, f.attitude.y, f.attitude.z],
            "min_altitude_m": min_alt,
            "on_ground": f.on_ground,
        }));
    }
    let launch_site = world
        .frames
        .central_body(e.frame)
        .and_then(|cid| world.frames.get(cid).ok().map(|n| n.radius))
        .unwrap_or(6_371_000.0);
    Ok(json!({
        "entity": id,
        "name": e.name,
        "frame": e.frame,
        "frame_name": frame_name,
        "central_body": central_name,
        "coordinate_system": "craft_local",
        // position_frame_m is the instantaneous COM position in the world/scene frame.
        "position_frame_m": p.to_array(),
        "position_root_m": pr.to_array(),
        "velocity_frame_m_s": v.to_array(),
        "velocity_root_m_s": pv.to_array(),
        "com_local_m": com_local_m.to_array(),
        "attitude": [q_att_v4.w, q_att_v4.x, q_att_v4.y, q_att_v4.z],
        "attitude_legacy_body_to_enu": [q_v4.w, q_v4.x, q_v4.y, q_v4.z],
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
        "control_authority": control_authority,
        "parts": parts_json,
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
        "controls": {
            "throttle": e.control.throttle,
            "pitch": e.control.pitch,
            "yaw": e.control.yaw,
            "roll": e.control.roll,
        },
        "assemblies": assemblies_json,
        "launch_site": {
            "ground_altitude_m": 0.0,
            "pad_top_altitude_m": 0.0,
            "earth_radius_m": launch_site,
        },
        "tags": e.tags,
    }))
}

/// v5 helper: lowest part-geometry point altitude of a free assembly above its central body's
/// ground sphere (surface_radius override handled by caller when available).
pub fn free_assembly_min_altitude(world: &World, f: &crate::state::FreeAssemblyRuntime) -> Option<f64> {
    let cid = world.frames.central_body(f.frame)?;
    let body = world.frames.get(cid).ok()?;
    let radius = body.radius;
    if radius <= 0.0 || f.collision_offsets_craft_m.is_empty() {
        return None;
    }
    let p = f.position_frame_m;
    let mut min_alt = f64::INFINITY;
    for off in &f.collision_offsets_craft_m {
        let off_legacy = crate::v4::v4_to_legacy(*off);
        let world_off = f.orientation_legacy.rotate_vec(off_legacy);
        let d = (p + world_off).norm() - radius;
        if d < min_alt { min_alt = d; }
    }
    if min_alt.is_finite() { Some(min_alt) } else { None }
}