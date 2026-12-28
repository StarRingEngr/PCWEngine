//! Thermal domain: two-node (skin + interior) lumped model with conduction between nodes,
//! radiation to the environment and aerodynamic / solar heat input; event driven overheat flag.

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub const STEFAN_BOLTZMANN: f64 = 5.670374419e-8;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ThermalConfig {
    pub initial_temp: f64,
    pub ambient_temp: f64,
    pub emissivity: f64,
    pub absorptivity: f64,
    /// Reference absorbing / radiating area (m²), overridable by entity tag "thermal_area".
    pub area: f64,
    pub heat_capacity_per_kg: f64,
    pub skin_mass_fraction: f64,
    /// Conductance skin↔interior per kg of total mass (W/(K·kg)).
    pub conduction_per_kg: f64,
    pub solar_flux: f64,
    pub overheat_temp: f64,
    pub max_internal_dt: f64,
    pub step_ticks: Option<u32>,
}

impl Default for ThermalConfig {
    fn default() -> Self {
        Self {
            initial_temp: 293.15,
            ambient_temp: 3.0,
            emissivity: 0.8,
            absorptivity: 1.0,
            area: 1.0,
            heat_capacity_per_kg: 900.0,
            skin_mass_fraction: 0.1,
            conduction_per_kg: 5.0,
            solar_flux: 0.0,
            overheat_temp: 1200.0,
            max_internal_dt: 1.0,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct ThermalNode {
    skin_temp: f64,
    interior_temp: f64,
    max_skin_temp: f64,
    overheat: bool,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct ThermalState {
    nodes: BTreeMap<EntityId, ThermalNode>,
}

pub struct ThermalModel {
    cfg: ThermalConfig,
    interval: u32,
    state: ThermalState,
}

impl ThermalModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64) -> Result<Self, String> {
        let cfg: ThermalConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("thermal config: {e}"))?;
        if cfg.heat_capacity_per_kg <= 0.0
            || cfg.emissivity < 0.0
            || cfg.absorptivity < 0.0
            || !(0.0..1.0).contains(&cfg.skin_mass_fraction)
            || cfg.max_internal_dt <= 0.0
            || cfg.initial_temp <= 0.0
            || cfg.area <= 0.0
        {
            return Err("thermal: invalid configuration".to_string());
        }
        let interval = compute_interval(1.0, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            interval,
            state: ThermalState::default(),
        })
    }
}

impl DomainModel for ThermalModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "thermal".to_string(),
            name: "Thermal (2-node lumped)".to_string(),
            precision: PrecisionLevel::Low,
            step_hint_s: 1.0,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec![],
            author: "PCWEngine AI".to_string(),
            description: "Skin/interior conduction + radiation + aero heat input; overheat events."
                .to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        if dt <= 0.0 {
            return;
        }
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        let cfg = self.cfg.clone();
        let substeps = ((dt / cfg.max_internal_dt).ceil() as u32).max(1);
        let h = dt / substeps as f64;
        for id in ids {
            let Some(e) = world.state.get(id) else {
                continue;
            };
            let mass = e.body.mass.max(1e-6);
            let area = e.tag_f64("thermal_area", cfg.area).max(1e-9);
            let node = self.state.nodes.entry(id).or_insert(ThermalNode {
                skin_temp: cfg.initial_temp,
                interior_temp: cfg.initial_temp,
                max_skin_temp: cfg.initial_temp,
                overheat: false,
            });
            let c_i = (mass * (1.0 - cfg.skin_mass_fraction) * cfg.heat_capacity_per_kg).max(1e-6);
            let c_s = (mass * cfg.skin_mass_fraction * cfg.heat_capacity_per_kg).max(1e-6);
            let g = cfg.conduction_per_kg * mass;
            let flux = world.diag.heat_flux.get(&id).copied().unwrap_or(0.0);
            let q_in = (flux * cfg.absorptivity + cfg.solar_flux * cfg.absorptivity) * area;
            for _ in 0..substeps {
                let t_s = node.skin_temp.max(1.0);
                let t_i = node.interior_temp.max(1.0);
                let t_env = cfg.ambient_temp.max(0.0);
                let p_rad = cfg.emissivity * STEFAN_BOLTZMANN * area * (t_s.powi(4) - t_env.powi(4));
                let q_cond = g * (t_s - t_i);
                let dts = (q_in - p_rad - q_cond) / c_s * h;
                let dti = q_cond / c_i * h;
                node.skin_temp = (t_s + dts).max(1.0);
                node.interior_temp = (t_i + dti).max(1.0);
                if node.skin_temp > node.max_skin_temp {
                    node.max_skin_temp = node.skin_temp;
                }
            }
            let peak = node.skin_temp.max(node.interior_temp);
            if peak > cfg.overheat_temp && !node.overheat {
                node.overheat = true;
                let data = json!({"temperature_k": peak, "limit_k": cfg.overheat_temp, "heat_flux_w_m2": flux});
                if let Some(n) = self.state.nodes.get_mut(&id) {
                    n.overheat = true;
                }
                world.emit(
                    kinds::THERMAL_OVERHEAT,
                    "thermal",
                    Some(id),
                    format!("thermal limit exceeded: {peak:.1} K > {:.1} K", cfg.overheat_temp),
                    data,
                );
            }
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state = serde_json::from_value(v.clone()).map_err(|e| format!("thermal state: {e}"))?;
        Ok(())
    }
}