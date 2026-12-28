//! Propulsion domain: parametric performance models for chemical, electric, NTP, Z-pinch and the
//! reserved FFRE interface.

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::math::Vec3;
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

/// Standard gravity used for Isp -> exhaust velocity conversion (m/s²).
pub const STANDARD_GRAVITY: f64 = 9.80665;

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum EngineKind {
    Chemical,
    Electric,
    Ntp,
    ZPinch,
    Ffre,
}

impl EngineKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            EngineKind::Chemical => "chemical",
            EngineKind::Electric => "electric",
            EngineKind::Ntp => "ntp",
            EngineKind::ZPinch => "z_pinch",
            EngineKind::Ffre => "ffre",
        }
    }
}

fn default_power_resource() -> String {
    "power".to_string()
}
fn default_thrust_dir() -> Vec3 {
    Vec3::X
}

/// Engine specification (parametric). Thrust is along +X of body by default.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EngineSpec {
    pub kind: EngineKind,
    #[serde(default)]
    pub name: String,
    /// Vacuum thrust at full throttle (N).
    pub thrust_vac: f64,
    /// Vacuum specific impulse (s).
    pub isp_vac: f64,
    /// Propellant resource key (e.g. "propellant", "xenon").
    #[serde(default = "default_prop")]
    pub propellant: String,
    /// Electric / thermal power draw at full throttle (W). 0 for chemical.
    #[serde(default)]
    pub power_draw_w: f64,
    #[serde(default = "default_power_resource")]
    pub power_resource: String,
    #[serde(default = "default_thrust_dir")]
    pub thrust_dir_body: Vec3,
    /// Optional metadata (source / precision / reference).
    #[serde(default)]
    pub metadata: BTreeMap<String, String>,
}

fn default_prop() -> String {
    "propellant".to_string()
}

impl EngineSpec {
    pub fn chemical(name: &str, thrust_vac: f64, isp_vac: f64) -> Self {
        EngineSpec {
            kind: EngineKind::Chemical,
            name: name.to_string(),
            thrust_vac,
            isp_vac,
            propellant: "propellant".to_string(),
            power_draw_w: 0.0,
            power_resource: "power".to_string(),
            thrust_dir_body: Vec3::X,
            metadata: BTreeMap::new(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct PropulsionConfig {
    pub g0: f64,
    pub step_ticks: Option<u32>,
}

impl Default for PropulsionConfig {
    fn default() -> Self {
        Self {
            g0: STANDARD_GRAVITY,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct PropulsionState {
    active: BTreeMap<EntityId, bool>,
    last_thrust: BTreeMap<EntityId, f64>,
    warned_ffre: BTreeSet<EntityId>,
    depleted_reported: BTreeSet<EntityId>,
}

pub struct PropulsionModel {
    cfg: PropulsionConfig,
    interval: u32,
    state: PropulsionState,
}

impl PropulsionModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64) -> Result<Self, String> {
        let cfg: PropulsionConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("propulsion config: {e}"))?;
        if !(cfg.g0 > 0.0) || !cfg.g0.is_finite() {
            return Err("propulsion g0 must be positive".to_string());
        }
        let interval = compute_interval(0.01, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            interval,
            state: PropulsionState::default(),
        })
    }
}

impl DomainModel for PropulsionModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "propulsion".to_string(),
            name: "Parametric Propulsion".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.01,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#3".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "Parametric thrust/Isp model: chemical, electric, NTP, Z-pinch; FFRE reserved."
                .to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            let (engine, was_active, throttle_in, ent_mass, prop_avail, power_avail, attitude, mount) = {
                let Some(e) = world.state.get(id) else {
                    continue;
                };
                let Some(eng) = e.engine.clone() else {
                    continue;
                };
                let was_active = *self.state.active.get(&id).unwrap_or(&false);
                let prop_avail = e
                    .resources
                    .get(&eng.propellant)
                    .map(|r| r.amount.max(0.0))
                    .unwrap_or(0.0);
                let power_avail = e
                    .resources
                    .get(&eng.power_resource)
                    .map(|r| r.amount.max(0.0))
                    .unwrap_or(0.0);
                (
                    eng,
                    was_active,
                    e.control.throttle.clamp(0.0, 1.0),
                    e.body.mass.max(1e-9),
                    prop_avail,
                    power_avail,
                    e.body.attitude,
                    e.engine_mount,
                )
            };
            let _ = ent_mass;

            // FFRE is reserved: interface exists, model is not defined yet.
            if engine.kind == EngineKind::Ffre {
                world.diag.engine_active.insert(id, false);
                world.diag.thrust_n.insert(id, 0.0);
                world.diag.mass_flow_kg_s.insert(id, 0.0);
                if throttle_in > 0.0 && self.state.warned_ffre.insert(id) {
                    world.emit(
                        kinds::PROPULSION_NOT_DEFINED,
                        "propulsion",
                        Some(id),
                        format!("FFRE engine '{}' is not defined; thrust suppressed", engine.name),
                        json!({"engine": engine.name, "kind": "ffre", "reason": "definition pending (see 12_OpenItems.md)"}),
                    );
                }
                if was_active {
                    self.state.active.insert(id, false);
                    self.state.last_thrust.insert(id, 0.0);
                    world.emit(
                        kinds::ENGINE_CUTOFF,
                        "propulsion",
                        Some(id),
                        "engine cutoff",
                        json!({"engine": engine.name}),
                    );
                }
                continue;
            }

            let mut throttle = throttle_in;
            if throttle > 0.0 && prop_avail <= 0.0 {
                throttle = 0.0;
            }
            // Power limit: available energy over this step caps throttle.
            if throttle > 0.0 && engine.power_draw_w > 0.0 {
                let need = engine.power_draw_w * throttle * dt;
                if need > power_avail && need > 0.0 {
                    throttle *= (power_avail / need).clamp(0.0, 1.0);
                }
            }
            let thrust_cmd = throttle * engine.thrust_vac;
            let mdot = if engine.isp_vac > 0.0 {
                thrust_cmd / (engine.isp_vac * self.cfg.g0)
            } else {
                0.0
            };
            let want_burn = mdot * dt;

            // Burn propellant & power.
            let mut consumed_prop = 0.0;
            if want_burn > 0.0 {
                if let Some(e) = world.state.get_mut(id) {
                    consumed_prop = e.consume_resource(&engine.propellant, want_burn);
                }
            }
            let actual_scale = if want_burn > 0.0 {
                (consumed_prop / want_burn).clamp(0.0, 1.0)
            } else if throttle > 0.0 {
                1.0
            } else {
                0.0
            };
            if throttle > 0.0 && engine.power_draw_w > 0.0 {
                let energy = engine.power_draw_w * throttle * dt * actual_scale;
                if energy > 0.0 {
                    if let Some(e) = world.state.get_mut(id) {
                        e.consume_resource(&engine.power_resource, energy);
                    }
                }
            }
            let thrust = thrust_cmd * actual_scale;
            let mdot_actual = mdot * actual_scale;

            if thrust > 0.0 {
                let dir_body = engine.thrust_dir_body.normalized();
                let dir_world = attitude.rotate_vec(dir_body);
                let (accel, torque_ang_acc) = {
                    let e = world.state.get_mut(id).unwrap();
                    let mass = e.body.mass.max(1e-9);
                    let accel = dir_world * (thrust / mass);
                    e.body.vel += accel * dt;
                    let ang_acc = if mount.norm_sq() > 0.0 {
                        let torque_b = mount.cross(dir_body * thrust);
                        e.body.inv_inertia.mul_vec(torque_b)
                    } else {
                        Vec3::ZERO
                    };
                    if ang_acc.norm_sq() > 0.0 {
                        e.body.ang_vel += ang_acc * dt;
                    }
                    (accel, ang_acc)
                };
                let _ = torque_ang_acc;
                world.add_load_accel(id, accel);
            }

            let active = thrust > 0.0;
            world.diag.engine_active.insert(id, active);
            world.diag.thrust_n.insert(id, thrust);
            world.diag.mass_flow_kg_s.insert(id, mdot_actual);
            if active && !was_active {
                world.emit(
                    kinds::ENGINE_IGNITION,
                    "propulsion",
                    Some(id),
                    format!("{} ignition", engine.name),
                    json!({"engine": engine.name, "kind": engine.kind.as_str(), "thrust_n": thrust, "mdot_kg_s": mdot_actual}),
                );
            }
            if !active && was_active {
                world.emit(
                    kinds::ENGINE_CUTOFF,
                    "propulsion",
                    Some(id),
                    format!("{} cutoff", engine.name),
                    json!({"engine": engine.name, "kind": engine.kind.as_str()}),
                );
            }
            if throttle_in > 0.0 && prop_avail <= 0.0 && self.state.depleted_reported.insert(id) {
                world.emit(
                    kinds::PROPELLANT_DEPLETED,
                    "propulsion",
                    Some(id),
                    format!("propellant '{}' depleted", engine.propellant),
                    json!({"resource": engine.propellant}),
                );
            }
            self.state.active.insert(id, active);
            self.state.last_thrust.insert(id, thrust);
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state = serde_json::from_value(v.clone()).map_err(|e| format!("propulsion state: {e}"))?;
        Ok(())
    }
}