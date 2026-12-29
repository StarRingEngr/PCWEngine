//! Domain plugin interface, model metadata and on-demand domain registry.

pub mod atmosphere;
pub mod flight_control;
pub mod ground;
pub mod ocean;
pub mod orbit;
pub mod propulsion;
pub mod structure;
pub mod thermal;

use crate::frames::FrameGraph;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum PrecisionLevel {
    Low,
    Medium,
    High,
    Reference,
}

/// Fixed domain execution order inside a tick (operator splitting on fixed boundaries).
pub const DOMAIN_ORDER: [&str; 8] = [
    "flight_control",
    "propulsion",
    "orbit",
    "atmosphere",
    "ocean",
    "ground",
    "thermal",
    "structure",
];

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ModelMeta {
    pub id: String,
    pub name: String,
    pub precision: PrecisionLevel,
    /// Suggested physical step (s); converted to an integer number of core ticks.
    pub step_hint_s: f64,
    pub step_ticks: Option<u32>,
    /// References to verification scenarios in 10_Verification.
    pub verification_refs: Vec<String>,
    pub author: String,
    pub description: String,
}

/// Model plugin interface: input = world state/environment, output = derivatives/events,
/// with declared precision level and step requirement.
pub trait DomainModel: Send {
    fn meta(&self) -> ModelMeta;
    /// Integer core-tick interval between steps (>= 1). Never a fractional multiple.
    fn interval_ticks(&self) -> u32;
    fn step(&mut self, world: &mut World, dt: f64);
    fn save_state(&self) -> Value;
    fn load_state(&mut self, v: &Value) -> Result<(), String>;
    fn validate(&self, _world: &World) -> Result<(), String> {
        Ok(())
    }
}

/// Convert a physical step hint into an integer number of core ticks.
pub fn compute_interval(step_hint_s: f64, step_ticks: Option<u32>, dt_core: f64) -> u32 {
    if let Some(t) = step_ticks {
        return t.max(1);
    }
    if dt_core <= 0.0 || step_hint_s <= dt_core {
        1
    } else {
        (step_hint_s / dt_core).round().max(1.0) as u32
    }
}

fn normalized_cfg(v: &Value) -> Result<Value, String> {
    if v.is_object() {
        Ok(v.clone())
    } else if v.is_null() || v.as_bool() == Some(true) {
        Ok(json!({}))
    } else {
        Err("domain config must be an object".to_string())
    }
}

pub fn build_domain(
    id: &str,
    cfg: &Value,
    dt_core: f64,
    frames: &FrameGraph,
) -> Result<Box<dyn DomainModel>, String> {
    let v = normalized_cfg(cfg)?;
    match id {
        "flight_control" => Ok(Box::new(flight_control::FlightControlModel::from_config(
            &v, dt_core,
        )?)),
        "propulsion" => Ok(Box::new(propulsion::PropulsionModel::from_config(&v, dt_core)?)),
        "orbit" => Ok(Box::new(orbit::OrbitModel::from_config(&v, dt_core)?)),
        "atmosphere" => Ok(Box::new(atmosphere::AtmosphereModel::from_config(
            &v, dt_core, frames,
        )?)),
        "ocean" => Ok(Box::new(ocean::OceanModel::from_config(&v, dt_core, frames)?)),
        "ground" => Ok(Box::new(ground::GroundModel::from_config(&v, dt_core, frames)?)),
        "thermal" => Ok(Box::new(thermal::ThermalModel::from_config(&v, dt_core)?)),
        "structure" => Ok(Box::new(structure::StructureModel::from_config(&v, dt_core)?)),
        other => Err(format!("unknown domain '{other}'")),
    }
}

/// Build only the domains present (and not disabled) in the scenario config, in fixed order.
pub fn build_domains(
    cfg: &BTreeMap<String, Value>,
    dt_core: f64,
    frames: &FrameGraph,
) -> Result<Vec<Box<dyn DomainModel>>, String> {
    for key in cfg.keys() {
        if !DOMAIN_ORDER.contains(&key.as_str()) {
            return Err(format!("unknown domain '{key}' in scenario config"));
        }
    }
    let mut out: Vec<Box<dyn DomainModel>> = Vec::new();
    for id in DOMAIN_ORDER {
        let Some(v) = cfg.get(id) else { continue };
        if v.get("enabled").and_then(|e| e.as_bool()) == Some(false) {
            continue;
        }
        out.push(build_domain(id, v, dt_core, frames)?);
    }
    Ok(out)
}

/// Metadata catalog for all built-in domains (for protocol `capabilities` queries and reports).
pub fn builtin_model_metas(dt_core: f64, frames: &FrameGraph) -> Vec<ModelMeta> {
    let mut out = Vec::new();
    for id in DOMAIN_ORDER {
        if let Ok(d) = build_domain(id, &json!({}), dt_core, frames) {
            out.push(d.meta());
        }
    }
    out
}