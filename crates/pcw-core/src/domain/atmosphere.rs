//! Atmosphere / reentry domain: exponential atmosphere, drag, lift and Sutton–Graves style
//! stagnation-point heat flux (parametric, per-entity overrides through tags: cd, area, cl, nose_radius).

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::frames::{FrameGraph, FrameId};
use crate::math::Vec3;
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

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
            description: "Exponential density, quadratic drag/lift, Sutton–Graves heat flux.".to_string(),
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
                continue;
            }

            let rho = self.cfg.rho0 * (-h / self.cfg.scale_height).exp();
            let omega = Vec3::new(0.0, 0.0, body.rotation_rate);
            let v_atm = omega.cross(pb);
            let v_rel = vb - v_atm;
            let speed = v_rel.norm();
            let q = 0.5 * rho * speed * speed;

            let mut accel = Vec3::ZERO;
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
            let flux = if rho > 1e-18 {
                self.cfg.heat_coeff * (rho / nose).sqrt() * speed * speed * speed
            } else {
                0.0
            };

            if accel.norm_sq() > 0.0 {
                if let Some(e) = world.state.get_mut(id) {
                    e.body.vel += accel * dt;
                }
                world.add_load_accel(id, accel);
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