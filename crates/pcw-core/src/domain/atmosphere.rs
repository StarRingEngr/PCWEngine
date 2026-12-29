//! Atmosphere / reentry domain: exponential atmosphere, drag, lift, Sutton–Graves style
//! stagnation-point heat flux, plus an optional full rigid-body aerodynamic model
//! (`aero_model: "full"`) with per-part drag/normal force, centre of pressure, restoring /
//! destabilising moments, rate damping and deployed parachute drag.

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::frames::{FrameGraph, FrameId};
use crate::math::Vec3;
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

/// Default sea-level atmospheric pressure (Pa).
pub const SEA_LEVEL_PRESSURE_PA: f64 = 101_325.0;

/// Ambient exponential-atmosphere pressure: p(h) = p0 * exp(-h/H), clamped to 0 above the top.
pub fn pressure_at_altitude(p0: f64, scale_height: f64, top_altitude: f64, altitude_m: f64) -> f64 {
    if !altitude_m.is_finite() || !p0.is_finite() || p0 <= 0.0 {
        return 0.0;
    }
    if altitude_m <= 0.0 {
        return p0;
    }
    if top_altitude > 0.0 && altitude_m >= top_altitude {
        return 0.0;
    }
    let h = scale_height.max(1e-9);
    p0 * (-altitude_m / h).exp()
}

/// Density from the same exponential profile (used by the shared environment helper).
pub fn density_at_altitude(rho0: f64, scale_height: f64, top_altitude: f64, altitude_m: f64) -> f64 {
    if !altitude_m.is_finite() || rho0 <= 0.0 {
        return 0.0;
    }
    if top_altitude > 0.0 && altitude_m >= top_altitude {
        return 0.0;
    }
    let h = scale_height.max(1e-9);
    let alt = altitude_m.max(0.0);
    rho0 * (-alt / h).exp()
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct AtmosphereConfig {
    /// Name of the body frame providing radius & rotation rate (e.g. "Earth").
    pub body: String,
    pub rho0: f64,
    pub scale_height: f64,
    pub top_altitude: f64,
    pub cd: f64,
    pub cl: f64,
    pub area: f64,
    /// Sea-level ambient pressure (Pa) for the exponential pressure profile.
    pub sea_level_pressure_pa: f64,
    /// "legacy" (default, point-mass tagged drag/lift) or "full" (per-part CP aero + moments + chutes).
    pub aero_model: String,
    /// Non-dimensional aero rate-damping coefficient used by aero_model=full.
    pub aero_damping_coeff: f64,
    /// Sutton–Graves style coefficient k in q̇ = k * sqrt(rho / Rn) * v^3  (W/m²).
    pub heat_coeff: f64,
    pub nose_radius: f64,
    pub heat_event_threshold: f64,
    pub step_ticks: Option<u32>,
}

impl Default for AtmosphereConfig {
    fn default() -> Self {
        Self {
            body: "Earth".to_string(),
            rho0: 1.225,
            scale_height: 8500.0,
            top_altitude: 200_000.0,
            cd: 0.5,
            cl: 0.0,
            area: 1.0,
            sea_level_pressure_pa: SEA_LEVEL_PRESSURE_PA,
            aero_model: "legacy".to_string(),
            aero_damping_coeff: 0.55,
            heat_coeff: 1.7415e-4,
            nose_radius: 0.5,
            heat_event_threshold: 1.0e5,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct AtmosphereState {
    heating_flag: BTreeMap<EntityId, bool>,
    max_heat_flux: BTreeMap<EntityId, f64>,
    max_dynamic_pressure: BTreeMap<EntityId, f64>,
    last_flux: BTreeMap<EntityId, f64>,
    last_q: BTreeMap<EntityId, f64>,
}

pub struct AtmosphereModel {
    cfg: AtmosphereConfig,
    body: FrameId,
    interval: u32,
    state: AtmosphereState,
}

impl AtmosphereModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64, frames: &FrameGraph) -> Result<Self, String> {
        let cfg: AtmosphereConfig = serde_json::from_value(cfg_value.clone())
            .map_err(|e| format!("atmosphere config: {e}"))?;
        if cfg.rho0 <= 0.0 || cfg.scale_height <= 0.0 || cfg.top_altitude <= 0.0 {
            return Err("atmosphere: rho0, scale_height and top_altitude must be positive".to_string());
        }
        if cfg.nose_radius <= 0.0 {
            return Err("atmosphere: nose_radius must be positive".to_string());
        }
        if !(cfg.sea_level_pressure_pa > 0.0) || !cfg.sea_level_pressure_pa.is_finite() {
            return Err("atmosphere: sea_level_pressure_pa must be positive".to_string());
        }
        if cfg.aero_model != "legacy" && cfg.aero_model != "full" {
            return Err(format!(
                "atmosphere: aero_model must be 'legacy' or 'full', got '{}'",
                cfg.aero_model
            ));
        }
        if !(cfg.aero_damping_coeff >= 0.0) || !cfg.aero_damping_coeff.is_finite() {
            return Err("atmosphere: aero_damping_coeff must be non-negative".to_string());
        }
        let body = frames
            .find_by_name(&cfg.body)
            .ok_or_else(|| format!("atmosphere: body frame '{}' not found", cfg.body))?;
        let interval = compute_interval(0.05, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            body,
            interval,
            state: AtmosphereState::default(),
        })
    }
}

impl DomainModel for AtmosphereModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "atmosphere".to_string(),
            name: "Exponential Atmosphere / Reentry".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.05,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#2".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "Exponential density/pressure, quadratic drag/lift, Sutton–Graves heat flux; optional full per-part CP aerodynamic moments, damping and parachute drag."
                .to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        let body = match world.frames.get(self.body) {
            Ok(b) => b.clone(),
            Err(_) => return,
        };
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            let Some(e) = world.state.get(id) else {
                continue;
            };
            let frame = e.frame;
            let p = e.frame_pos();
            let v = e.body.vel;
            let mass = e.body.mass.max(1e-9);
            let cd = e.tag_f64("cd", self.cfg.cd);
            let cl = e.tag_f64("cl", self.cfg.cl);
            let area = e.tag_f64("area", self.cfg.area);
            let nose = e.tag_f64("nose_radius", self.cfg.nose_radius).max(1e-6);

            let (pb, vb) = world.frames.transform_state(frame, self.body, p, v);
            let r = pb.norm();
            let h = r - body.radius;

            if h < 0.0 || h > self.cfg.top_altitude || r <= 0.0 {
                self.state.last_flux.insert(id, 0.0);
                self.state.last_q.insert(id, 0.0);
                world.diag.heat_flux.insert(id, 0.0);
                world.diag.dynamic_pressure.insert(id, 0.0);
                self.state.heating_flag.insert(id, false);
                if let Some(e) = world.state.get_mut(id) {
                    if let Some(fc) = e.flight_control.as_mut() {
                        fc.aero_torque_nm = Vec3::ZERO;
                        fc.center_of_pressure_z_m = 0.0;
                        fc.angle_of_attack_deg = 0.0;
                        fc.sideslip_deg = 0.0;
                    }
                }
                continue;
            }

            let rho = self.cfg.rho0 * (-h / self.cfg.scale_height).exp();
            let omega = Vec3::new(0.0, 0.0, body.rotation_rate);
            let v_atm = omega.cross(pb);
            let v_rel = vb - v_atm;
            let speed = v_rel.norm();
            let q = 0.5 * rho * speed * speed;

            let full = self.cfg.aero_model == "full";
            let mut accel = Vec3::ZERO;
            let mut aero_torque = Vec3::ZERO;
            let mut alpha_deg = 0.0_f64;
            let mut beta_deg = 0.0_f64;
            let mut cp_z = 0.0_f64;

            if !full {
                // Legacy point-mass drag/lift (unchanged behaviour for old scenarios).
                if speed > 1e-9 {
                    let k = 0.5 * rho * speed / mass;
                    accel += v_rel * (-(k * cd * area));
                    if cl.abs() > 0.0 {
                        let up = pb.normalized();
                        let v_hat = v_rel / speed;
                        let up_perp = up - v_hat * up.dot(v_hat);
                        let lift_dir = up_perp.normalized();
                        accel += lift_dir * (k * cl * area * speed);
                    }
                }
            }

            // Parachute drag is active whenever a chute is deployed (both aero modes), applied at COM.
            // In rigid-body ground mode a chute that is in ground contact / clamped / stably
            // landed deflates and stops pulling (it must never drag the craft along or lift it).
            let rigid_grounded = e
                .tags
                .get("ground_collision_model")
                .map(|s| s == "rigid_body")
                .unwrap_or(false)
                && (e.landed
                    || e.tag_bool("in_ground_contact", false)
                    || e.tag_bool("launch_clamp", false));
            if let Some(asm) = &e.assembly {
                let mut chute_cda = 0.0_f64;
                for part in &asm.parts {
                    if let Some(ch) = &part.parachute {
                        if e.parachute_deployed(part.uid) {
                            chute_cda += ch.drag_coefficient * ch.canopy_area_m2;
                        }
                    }
                }
                if chute_cda > 0.0 && speed > 1e-9 && !rigid_grounded {
                    // Drag opposite the relative wind (frame axes), applied at COM.
                    accel += v_rel * (-(q * chute_cda / (speed * mass)));
                }
            }

            if full {
                if let Some(asm) = &e.assembly {
                    let (_, v_rel_ent) =
                        world.frames.transform_state(self.body, frame, pb, v_rel);
                    let v_b = e.body.attitude.rotate_vec_inv(v_rel_ent);
                    let v_along = -v_b.z; // component along the nose (-Z)
                    if speed > 1e-9 {
                        alpha_deg = v_b.y.atan2(v_along).to_degrees();
                        beta_deg = v_b.x.atan2(v_along).to_degrees();
                    }
                    let mut cda_sum = 0.0_f64;
                    let mut cna_sum = 0.0_f64;
                    let mut cn_z_sum = 0.0_f64;
                    let mut area_ref = 0.0_f64;
                    let mut z_min = f64::INFINITY;
                    let mut z_max = f64::NEG_INFINITY;
                    for part in &asm.parts {
                        let a = &part.aero;
                        if a.reference_area_m2 <= 0.0 {
                            continue;
                        }
                        cda_sum += a.drag_coefficient.max(0.0) * a.reference_area_m2;
                        let w = a.normal_force_slope_per_rad.max(0.0) * a.reference_area_m2;
                        cna_sum += w;
                        cn_z_sum += w * part.pos_local.z;
                        area_ref = area_ref.max(a.reference_area_m2);
                        z_min = z_min.min(part.pos_local.z);
                        z_max = z_max.max(part.pos_local.z);
                    }
                    if cna_sum > 0.0 {
                        cp_z = cn_z_sum / cna_sum;
                    }
                    let l_ref = if z_max.is_finite() && z_min.is_finite() {
                        (z_max - z_min).max(0.5)
                    } else {
                        1.0
                    };
                    if speed > 1e-9 && area_ref > 0.0 {
                        let v_hat = v_b / speed;
                        let nose_axis = Vec3::new(0.0, 0.0, -1.0);
                        let v_perp = v_b - nose_axis * v_b.dot(nose_axis);
                        let f_drag_b = v_hat * (-q * cda_sum);
                        let f_norm_b = (v_perp / speed) * (-q * cna_sum);
                        let f_b = f_drag_b + f_norm_b;
                        let f_frame = e.body.attitude.rotate_vec(f_b);
                        accel += f_frame / mass;
                        let r_cp = Vec3::new(0.0, 0.0, cp_z);
                        aero_torque += r_cp.cross(f_b);
                        // Rate damping scaled by dynamic pressure and geometry; vanishes in vacuum/low speed.
                        let damp_c = self.cfg.aero_damping_coeff
                            * q
                            * area_ref
                            * l_ref
                            * l_ref
                            / speed.max(1.0);
                        aero_torque -= e.body.ang_vel * damp_c;
                    }
                }
            }

            let flux = if rho > 1e-18 {
                self.cfg.heat_coeff * (rho / nose).sqrt() * speed * speed * speed
            } else {
                0.0
            };

            if accel.norm_sq() > 0.0 || aero_torque.norm_sq() > 0.0 {
                if let Some(e) = world.state.get_mut(id) {
                    e.body.vel += accel * dt;
                    if aero_torque.norm_sq() > 0.0 {
                        let ang_acc = e.body.inv_inertia.mul_vec(aero_torque);
                        e.body.ang_vel += ang_acc * dt;
                    }
                    if let Some(fc) = e.flight_control.as_mut() {
                        fc.aero_torque_nm = aero_torque;
                        fc.center_of_pressure_z_m = cp_z;
                        fc.angle_of_attack_deg = alpha_deg;
                        fc.sideslip_deg = beta_deg;
                    }
                }
                if accel.norm_sq() > 0.0 {
                    world.add_load_accel(id, accel);
                }
            } else if let Some(e) = world.state.get_mut(id) {
                if let Some(fc) = e.flight_control.as_mut() {
                    fc.aero_torque_nm = Vec3::ZERO;
                    fc.center_of_pressure_z_m = cp_z;
                    fc.angle_of_attack_deg = alpha_deg;
                    fc.sideslip_deg = beta_deg;
                }
            }
            world.diag.heat_flux.insert(id, flux);
            world.diag.dynamic_pressure.insert(id, q);
            self.state.last_flux.insert(id, flux);
            self.state.last_q.insert(id, q);
            let mf = self.state.max_heat_flux.entry(id).or_insert(0.0);
            if flux > *mf {
                *mf = flux;
            }
            let mq = self.state.max_dynamic_pressure.entry(id).or_insert(0.0);
            if q > *mq {
                *mq = q;
            }
            let above = flux >= self.cfg.heat_event_threshold;
            let prev = *self.state.heating_flag.get(&id).unwrap_or(&false);
            if above && !prev {
                world.emit(
                    kinds::ATMOSPHERIC_HEATING,
                    "atmosphere",
                    Some(id),
                    format!("atmospheric heating threshold crossed: {flux:.3e} W/m^2"),
                    json!({"heat_flux_w_m2": flux, "speed_m_s": speed, "altitude_m": h, "dynamic_pressure_pa": q}),
                );
            }
            self.state.heating_flag.insert(id, above);
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state =
            serde_json::from_value(v.clone()).map_err(|e| format!("atmosphere state: {e}"))?;
        Ok(())
    }
}