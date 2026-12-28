//! Ground domain: terrain contact on a reference sphere, landing / impact events, friction and
//! simplified rover traction.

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
pub struct GroundConfig {
    pub body: String,
    /// Surface radius (m); 0 means the body's mean radius.
    pub surface_radius: f64,
    pub restitution: f64,
    pub friction_mu: f64,
    pub landed_speed_threshold: f64,
    pub crash_speed: f64,
    pub step_ticks: Option<u32>,
}

impl Default for GroundConfig {
    fn default() -> Self {
        Self {
            body: "Earth".to_string(),
            surface_radius: 0.0,
            restitution: 0.0,
            friction_mu: 0.5,
            landed_speed_threshold: 5.0,
            crash_speed: 100.0,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct GroundState {
    in_contact: BTreeMap<EntityId, bool>,
    landed_reported: BTreeMap<EntityId, bool>,
    last_impact_speed: BTreeMap<EntityId, f64>,
}

pub struct GroundModel {
    cfg: GroundConfig,
    body: FrameId,
    interval: u32,
    state: GroundState,
}

impl GroundModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64, frames: &FrameGraph) -> Result<Self, String> {
        let cfg: GroundConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("ground config: {e}"))?;
        if !(0.0..=1.0).contains(&cfg.restitution) || cfg.friction_mu < 0.0 {
            return Err("ground: restitution must be 0..1 and friction_mu >= 0".to_string());
        }
        let body = frames
            .find_by_name(&cfg.body)
            .ok_or_else(|| format!("ground: body frame '{}' not found", cfg.body))?;
        let interval = compute_interval(0.01, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            body,
            interval,
            state: GroundState::default(),
        })
    }
}

impl DomainModel for GroundModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "ground".to_string(),
            name: "Ground (sphere terrain contact)".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.01,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#2".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "Spherical surface contact, inelastic impact + friction, rover traction.".to_string(),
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
        let r_surf = if self.cfg.surface_radius > 0.0 {
            self.cfg.surface_radius
        } else {
            body.radius
        };
        if r_surf <= 0.0 {
            return;
        }
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            let Some(e) = world.state.get(id) else {
                continue;
            };
            let frame = e.frame;
            let p = e.frame_pos();
            let v = e.body.vel;
            let contact_radius = e.tag_f64("contact_radius", 0.0).max(0.0);
            let drive_accel = e.tag_f64("drive_accel", 0.0);
            let throttle = clamp(e.control.throttle, 0.0, 1.0);
            let attitude = e.body.attitude;
            let was_contact = *self.state.in_contact.get(&id).unwrap_or(&false);

            let (pb, vb) = world.frames.transform_state(frame, self.body, p, v);
            let r = pb.norm();
            let limit = r_surf + contact_radius;
            if r > limit || r <= 1e-6 {
                if was_contact {
                    self.state.in_contact.insert(id, false);
                    self.state.landed_reported.insert(id, false);
                    if let Some(e) = world.state.get_mut(id) {
                        e.landed = false;
                    }
                    world.emit(
                        kinds::LIFTOFF,
                        "ground",
                        Some(id),
                        "left the surface",
                        json!({"altitude_m": r - r_surf}),
                    );
                }
                continue;
            }
            let up = pb / r;
            let p_new = up * limit;
            let v_rad = vb.dot(up);
            let v_t = vb - up * v_rad;
            let mut v_rad_new = v_rad;
            let mut v_t_new = v_t;
            let driven = throttle > 0.0 && drive_accel > 0.0;
            let mut impact_data: Option<Value> = None;
            if !was_contact {
                // First touch: impact impulse.
                let impact_speed = vb.norm();
                let radial_speed = (-v_rad).max(0.0);
                let lat_deg = (p_new.z / p_new.norm()).clamp(-1.0, 1.0).asin().to_degrees();
                let lon_deg = p_new.y.atan2(p_new.x).to_degrees();
                impact_data = Some(json!({
                    "impact_speed_m_s": impact_speed,
                    "radial_impact_speed_m_s": radial_speed,
                    "position_body_frame_m": p_new.to_array(),
                    "latitude_deg": lat_deg,
                    "longitude_deg": lon_deg,
                    "body": body.name,
                    "crashed": impact_speed > e.tag_f64("crash_speed", self.cfg.crash_speed),
                }));
                self.state.last_impact_speed.insert(id, impact_speed);
                self.state.in_contact.insert(id, true);
                self.state.landed_reported.insert(id, false);
            }
            if v_rad_new < 0.0 {
                // Normal impulse: v_rad' = -e * v_rad (inelastic for e = 0).
                let jn = -(1.0 + self.cfg.restitution) * v_rad_new;
                v_rad_new = -self.cfg.restitution * v_rad_new;
                let vt_mag = v_t_new.norm();
                // Driven rovers supply their own traction; resting gravity impulses must not
                // cancel wheel thrust through Coulomb friction every tick.
                if vt_mag > 1e-12 && self.cfg.friction_mu > 0.0 && !driven {
                    let reduction = (self.cfg.friction_mu * jn / vt_mag).min(1.0);
                    v_t_new = v_t_new * (1.0 - reduction);
                }
            }
            // Sustained contact: rover traction or Coulomb friction.
            if driven {
                let fwd = attitude.rotate_vec(Vec3::X);
                let fwd_t = fwd.reject_from(up);
                if fwd_t.norm_sq() > 1e-12 {
                    v_t_new += fwd_t.normalized() * (throttle * drive_accel * dt);
                }
            } else if v_rad_new.abs() < 1e-6 {
                let g_local = if body.mu > 0.0 && r > 1.0 {
                    body.mu / (r * r)
                } else {
                    0.0
                };
                let dv = self.cfg.friction_mu * g_local * dt;
                let vt_mag = v_t_new.norm();
                if vt_mag > 0.0 {
                    let f = ((vt_mag - dv).max(0.0) / vt_mag).max(0.0);
                    v_t_new = v_t_new * f;
                }
            }
            let vb_new = v_t_new + up * v_rad_new.max(0.0);
            let (p_ent_new, v_ent_new) = world.frames.transform_state(self.body, frame, p_new, vb_new);
            let dv = v_ent_new - v;
            {
                let e = world.state.get_mut(id).unwrap();
                e.set_frame_pos(p_ent_new);
                e.body.vel = v_ent_new;
            }
            if dv.norm_sq() > 0.0 {
                world.add_load_accel(id, dv / dt.max(1e-9));
            }
            if let Some(data) = impact_data {
                let contact_ev = world.emit(
                    kinds::GROUND_CONTACT,
                    "ground",
                    Some(id),
                    "surface contact",
                    data.clone(),
                );
                world.emit_child(
                    kinds::GROUND_IMPACT,
                    "ground",
                    Some(id),
                    "surface impact",
                    data,
                    Some(contact_ev),
                );
            }
            let post_speed = vb_new.norm();
            let reported = *self.state.landed_reported.get(&id).unwrap_or(&false);
            if !reported && post_speed <= self.cfg.landed_speed_threshold && v_rad_new <= 1e-6 {
                self.state.landed_reported.insert(id, true);
                if let Some(e) = world.state.get_mut(id) {
                    e.landed = true;
                }
                world.emit(
                    kinds::LANDED,
                    "ground",
                    Some(id),
                    "landed",
                    json!({"speed_m_s": post_speed, "body": body.name}),
                );
            }
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state = serde_json::from_value(v.clone()).map_err(|e| format!("ground state: {e}"))?;
        Ok(())
    }
}