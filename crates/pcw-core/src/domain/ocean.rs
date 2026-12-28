//! Ocean domain: simplified buoyancy on a mean water surface, wave orbital velocity and
//! hydrodynamic drag for floating / sailing bodies.

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::frames::{FrameGraph, FrameId};
use crate::math::{clamp, Vec3};
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct OceanConfig {
    pub body: String,
    /// Water surface offset from body mean radius (m).
    pub water_level: f64,
    pub water_density: f64,
    /// Fallback surface gravity when the body has no GM (m/s²).
    pub gravity: f64,
    pub vessel_height: f64,
    pub area_horizontal: f64,
    pub cd_horizontal: f64,
    pub wave_amplitude: f64,
    pub wave_length: f64,
    pub wave_period: f64,
    pub step_ticks: Option<u32>,
}

impl Default for OceanConfig {
    fn default() -> Self {
        Self {
            body: "Earth".to_string(),
            water_level: 0.0,
            water_density: 1025.0,
            gravity: 9.80665,
            vessel_height: 2.0,
            area_horizontal: 4.0,
            cd_horizontal: 0.8,
            wave_amplitude: 0.5,
            wave_length: 50.0,
            wave_period: 6.0,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct OceanState {
    submerged_frac: BTreeMap<EntityId, f64>,
    in_water: BTreeMap<EntityId, bool>,
    buoyancy_accel: BTreeMap<EntityId, f64>,
}

pub struct OceanModel {
    cfg: OceanConfig,
    body: FrameId,
    interval: u32,
    state: OceanState,
}

impl OceanModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64, frames: &FrameGraph) -> Result<Self, String> {
        let cfg: OceanConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("ocean config: {e}"))?;
        if cfg.water_density <= 0.0 || cfg.vessel_height <= 0.0 || cfg.area_horizontal <= 0.0 {
            return Err("ocean: density, vessel_height and area_horizontal must be positive".to_string());
        }
        if cfg.wave_period <= 0.0 || cfg.wave_length <= 0.0 || cfg.wave_amplitude < 0.0 {
            return Err("ocean: invalid wave parameters".to_string());
        }
        let body = frames
            .find_by_name(&cfg.body)
            .ok_or_else(|| format!("ocean: body frame '{}' not found", cfg.body))?;
        let interval = compute_interval(0.01, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            body,
            interval,
            state: OceanState::default(),
        })
    }
}

impl DomainModel for OceanModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "ocean".to_string(),
            name: "Ocean (buoyancy + wave + drag)".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.01,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#3".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "Prism-volume buoyancy, sinusoidal wave velocity, quadratic drag.".to_string(),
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
        let t = world.coord_time;
        let cfg = self.cfg.clone();
        let wave_k = if cfg.wave_length > 0.0 {
            std::f64::consts::TAU / cfg.wave_length
        } else {
            0.0
        };
        let wave_omega = std::f64::consts::TAU / cfg.wave_period.max(1e-6);

        for id in ids {
            let Some(e) = world.state.get(id) else {
                continue;
            };
            let frame = e.frame;
            let p = e.frame_pos();
            let v = e.body.vel;
            let mass = e.body.mass.max(1e-9);
            let height = e.tag_f64("vessel_height", cfg.vessel_height).max(1e-6);
            let area = e.tag_f64("area_horizontal", cfg.area_horizontal).max(0.0);
            let cd = e.tag_f64("cd_horizontal", cfg.cd_horizontal);

            let (pb, vb) = world.frames.transform_state(frame, self.body, p, v);
            let r = pb.norm();
            let r_water = body.radius + cfg.water_level;
            let h = r - r_water;
            let d = clamp(height * 0.5 - h, 0.0, height);
            let mut frac = d / height;
            if frac < 1e-9 {
                frac = 0.0;
            }
            let prev_in = *self.state.in_water.get(&id).unwrap_or(&false);
            if frac <= 0.0 {
                if prev_in {
                    world.emit(
                        kinds::OCEAN_EXIT,
                        "ocean",
                        Some(id),
                        "body left the water",
                        json!({"altitude_m": h}),
                    );
                }
                self.state.in_water.insert(id, false);
                self.state.submerged_frac.insert(id, 0.0);
                self.state.buoyancy_accel.insert(id, 0.0);
                continue;
            }
            let g = if body.mu > 0.0 && r > 1.0 {
                body.mu / (r * r)
            } else {
                cfg.gravity
            };
            let up = if r > 0.0 { pb / r } else { Vec3::Z };
            // Buoyancy: rho * g * V_submerged / m upward.
            let volume_sub = area * d;
            let a_buoy = cfg.water_density * g * volume_sub / mass;
            // Water co-rotation + wave orbital velocity (vertical).
            let omega = Vec3::new(0.0, 0.0, body.rotation_rate);
            let v_water = omega.cross(pb);
            let phase = wave_k * pb.x - wave_omega * t;
            let wave_v = Vec3::new(0.0, 0.0, cfg.wave_amplitude * wave_omega * phase.cos() * frac);
            let v_rel = vb - v_water - wave_v;
            let speed = v_rel.norm();
            let a_drag = if speed > 1e-12 {
                v_rel * (-0.5 * frac * cfg.water_density * cd * area / mass * speed)
            } else {
                Vec3::ZERO
            };
            let accel = up * a_buoy + a_drag;

            if let Some(e) = world.state.get_mut(id) {
                e.body.vel += accel * dt;
                if frac >= 0.999 {
                    // Fully submerged: no ground support, clear landed flag.
                    e.landed = false;
                }
            }
            world.add_load_accel(id, accel);
            if !prev_in {
                let speed_now = vb.norm();
                world.emit(
                    kinds::OCEAN_ENTRY,
                    "ocean",
                    Some(id),
                    "body entered the water",
                    json!({"speed_m_s": speed_now, "submerged_fraction": frac, "altitude_m": h}),
                );
            }
            self.state.in_water.insert(id, true);
            self.state.submerged_frac.insert(id, frac);
            self.state.buoyancy_accel.insert(id, a_buoy);
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state = serde_json::from_value(v.clone()).map_err(|e| format!("ocean state: {e}"))?;
        Ok(())
    }
}