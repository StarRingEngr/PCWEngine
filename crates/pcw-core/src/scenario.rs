//! Scenario definition (frames, domains, entities, scripted commands) and instantiation helpers.

use crate::builder::{build_assembly, PartCatalog, PartPlacement};
use crate::command::{Command, Permission};
use crate::domain::propulsion::EngineSpec;
use crate::frames::FrameGraph;
use crate::math::{Mat3, Quat, Vec3};
use crate::scheduler::TimeMode;
use crate::stage::{validate_stage_plan, StageDef, StageRuntimeState};
use crate::state::{
    EngineRuntimeState, Entity, HistoryConfig, ResourceState, RigidBody,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

fn default_root_name() -> String {
    "GalacticBarycenter".to_string()
}
fn one() -> f64 {
    1.0
}
fn default_kind() -> String {
    "vessel".to_string()
}
fn default_rebase() -> f64 {
    1.0e8
}
fn default_source() -> String {
    "scenario".to_string()
}
fn default_density() -> f64 {
    1.0
}
fn default_frame_kind() -> String {
    "planet".to_string()
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FrameDef {
    pub name: String,
    #[serde(default = "default_frame_kind")]
    pub kind: String,
    /// Parent body name; None attaches directly to the root frame.
    #[serde(default)]
    pub parent: Option<String>,
    pub mu: f64,
    #[serde(default)]
    pub radius: f64,
    #[serde(default)]
    pub soi_radius: f64,
    #[serde(default)]
    pub pos: Vec3,
    #[serde(default)]
    pub vel: Vec3,
    #[serde(default)]
    pub rotation_rate: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ResourceDef {
    pub amount: f64,
    /// 0 or missing => capacity = amount.
    #[serde(default)]
    pub capacity: f64,
    #[serde(default = "default_density")]
    pub density: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EntityDef {
    pub name: String,
    #[serde(default = "default_kind")]
    pub kind: String,
    pub frame: String,
    /// Physical position relative to the frame origin (m).
    #[serde(default)]
    pub pos: Vec3,
    #[serde(default)]
    pub vel: Vec3,
    #[serde(default)]
    pub attitude: Quat,
    #[serde(default)]
    pub ang_vel: Vec3,
    #[serde(default)]
    pub mass: Option<f64>,
    #[serde(default)]
    pub dry_mass: Option<f64>,
    #[serde(default)]
    pub inertia_diag: Option<Vec3>,
    #[serde(default)]
    pub resources: BTreeMap<String, ResourceDef>,
    /// Optional placed-part graph; when present the assembly aggregates mass/COM/inertia/resources.
    #[serde(default)]
    pub parts: Option<Vec<PartPlacement>>,
    #[serde(default)]
    pub engine: Option<EngineSpec>,
    /// Optional normative staged activation plan (same schema as craft.stage_plan[]).
    #[serde(default)]
    pub stage_plan: Option<Vec<StageDef>>,
    #[serde(default)]
    pub throttle: f64,
    #[serde(default)]
    pub tags: BTreeMap<String, String>,
    #[serde(default)]
    pub landed: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ScheduledCommand {
    pub tick: u64,
    #[serde(default = "default_source")]
    pub source: String,
    pub command: Command,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Scenario {
    pub name: String,
    #[serde(default)]
    pub description: String,
    /// Base fixed step (s).
    pub dt_core: f64,
    #[serde(default = "default_root_name")]
    pub root_name: String,
    #[serde(default)]
    pub root_mu: f64,
    #[serde(default)]
    pub time_mode: TimeMode,
    #[serde(default = "one")]
    pub initial_time_scale: f64,
    #[serde(default)]
    pub min_time_scale: Option<f64>,
    #[serde(default)]
    pub per_tick_budget_us: Option<f64>,
    #[serde(default)]
    pub seed: u64,
    #[serde(default = "default_rebase")]
    pub rebase_threshold: f64,
    #[serde(default)]
    pub history: HistoryConfig,
    /// Permissions explicitly granted by the human-authored scenario file.
    #[serde(default)]
    pub granted: Vec<Permission>,
    #[serde(default)]
    pub frames: Vec<FrameDef>,
    /// Domain id -> config object. Only listed, enabled domains are loaded.
    #[serde(default)]
    pub domains: BTreeMap<String, Value>,
    #[serde(default)]
    pub entities: Vec<EntityDef>,
    /// Scripted commands for headless `run` (tick-indexed).
    #[serde(default)]
    pub commands: Vec<ScheduledCommand>,
}

impl Default for Scenario {
    fn default() -> Self {
        Self {
            name: "unnamed".to_string(),
            description: String::new(),
            dt_core: 1.0,
            root_name: default_root_name(),
            root_mu: 0.0,
            time_mode: TimeMode::SinglePlayer,
            initial_time_scale: 1.0,
            min_time_scale: None,
            per_tick_budget_us: None,
            seed: 0,
            rebase_threshold: default_rebase(),
            history: HistoryConfig::default(),
            granted: Vec::new(),
            frames: Vec::new(),
            domains: BTreeMap::new(),
            entities: Vec::new(),
            commands: Vec::new(),
        }
    }
}

impl Scenario {
    pub fn validate(&self) -> Result<(), String> {
        if !(self.dt_core > 0.0) || !self.dt_core.is_finite() {
            return Err("scenario: dt_core must be positive and finite".to_string());
        }
        if !(self.initial_time_scale > 0.0) || !self.initial_time_scale.is_finite() {
            return Err("scenario: initial_time_scale must be positive".to_string());
        }
        if !(self.rebase_threshold > 0.0) {
            return Err("scenario: rebase_threshold must be positive".to_string());
        }
        if let Some(min) = self.min_time_scale {
            if !(min > 0.0) || min > self.initial_time_scale {
                return Err("scenario: min_time_scale must be in (0, initial_time_scale]".to_string());
            }
        }
        if self.name.is_empty() {
            return Err("scenario: name must not be empty".to_string());
        }
        Ok(())
    }

    pub fn build_frames(&self) -> Result<FrameGraph, String> {
        let mut fg = FrameGraph::new(&self.root_name);
        fg.set_root_gravity(self.root_mu);
        for f in &self.frames {
            let parent = match &f.parent {
                Some(p) => fg
                    .find_by_name(p)
                    .ok_or_else(|| format!("frame '{}' references unknown parent '{p}'", f.name))?,
                None => fg.root,
            };
            fg.add_body(
                parent,
                &f.name,
                &f.kind,
                f.mu,
                f.radius,
                f.soi_radius,
                f.pos,
                f.vel,
                f.rotation_rate,
            )?;
        }
        fg.validate()?;
        Ok(fg)
    }

    pub fn build_entity(
        &self,
        def: &EntityDef,
        id: u32,
        frames: &FrameGraph,
        catalog: &PartCatalog,
    ) -> Result<Entity, String> {
        let frame = frames
            .find_by_name(&def.frame)
            .ok_or_else(|| format!("entity '{}' references unknown frame '{}'", def.name, def.frame))?;
        if !def.pos.is_finite() || !def.vel.is_finite() {
            return Err(format!("entity '{}' has non-finite state", def.name));
        }
        let mut entity;
        if let Some(parts) = &def.parts {
            let mut asm = build_assembly(parts, catalog)
                .map_err(|e| format!("entity '{}': {e}", def.name))?;
            // Scenario-level engine override (legacy single-engine scenarios / tests): apply it
            // to the first engine part so the assembly remains the single source of truth.
            if let Some(eng) = &def.engine {
                if let Some(part) = asm.parts.iter_mut().find(|p| p.engine.is_some()) {
                    part.engine = Some(eng.clone());
                }
            }
            if asm.total_mass <= 0.0 {
                return Err(format!("entity '{}' assembly has zero mass", def.name));
            }
            let mut body = RigidBody::with_inertia(asm.total_mass, asm.dry_mass, asm.inertia);
            body.pos = def.pos;
            body.vel = def.vel;
            body.attitude = def.attitude.normalize();
            body.ang_vel = def.ang_vel;
            entity = Entity::new(id, &def.name, &def.kind, body);
            entity.resources = asm.total_resources.clone();
            if let Some(eng) = &def.engine {
                entity.engine = Some(eng.clone());
                entity.engine_mount = asm
                    .parts
                    .iter()
                    .find(|p| p.engine.is_some())
                    .map(|p| p.pos_local)
                    .unwrap_or(Vec3::ZERO);
            } else if let Some((spec, mount)) = asm.engine_mount_and_spec() {
                entity.engine = Some(spec);
                entity.engine_mount = mount;
            }
            entity.assembly = Some(asm);
        } else {
            let mut resources = BTreeMap::new();
            let mut res_mass = 0.0;
            for (kind, rd) in &def.resources {
                if rd.amount < 0.0 || rd.density < 0.0 {
                    return Err(format!("entity '{}' resource '{kind}' invalid", def.name));
                }
                let cap = if rd.capacity > 0.0 { rd.capacity } else { rd.amount };
                res_mass += rd.amount * rd.density;
                resources.insert(
                    kind.clone(),
                    ResourceState {
                        kind: kind.clone(),
                        amount: rd.amount,
                        capacity: cap,
                        density: rd.density,
                    },
                );
            }
            let mass = match def.mass {
                Some(m) if m > 0.0 => m,
                Some(_) => return Err(format!("entity '{}' mass must be positive", def.name)),
                None => def.dry_mass.unwrap_or(100.0) + res_mass,
            };
            let dry = def.dry_mass.unwrap_or((mass - res_mass).max(0.0));
            let inertia = match def.inertia_diag {
                Some(d) => {
                    if d.x <= 0.0 || d.y <= 0.0 || d.z <= 0.0 {
                        return Err(format!("entity '{}' inertia_diag must be positive", def.name));
                    }
                    Mat3::from_diag(d)
                }
                None => Mat3::from_diag(Vec3::splat((mass * 0.01).max(1e-6))),
            };
            let mut body = RigidBody::with_inertia(mass, dry, inertia);
            body.pos = def.pos;
            body.vel = def.vel;
            body.attitude = def.attitude.normalize();
            body.ang_vel = def.ang_vel;
            entity = Entity::new(id, &def.name, &def.kind, body);
            entity.resources = resources;
            entity.engine = def.engine.clone();
        }
        entity.frame = frame;
        entity.local_anchor = Vec3::ZERO;
        entity.control.throttle = def.throttle.clamp(0.0, 1.0);
        entity.tags = def.tags.clone();
        let ground_rigid = self
            .domains
            .get("ground")
            .and_then(|g| g.get("collision_model"))
            .and_then(|v| v.as_str())
            == Some("rigid_body");
        if ground_rigid {
            entity
                .tags
                .insert("ground_collision_model".to_string(), "rigid_body".to_string());
        }
        entity.landed = def.landed;
        entity.alive = true;

        // Runtime stage / engine / parachute state initialization.
        if let Some(plan) = &def.stage_plan {
            validate_stage_plan(&entity, plan)
                .map_err(|e| format!("entity '{}': {e}", def.name))?;
            entity.stage_runtime = StageRuntimeState::for_plan(Some(plan));
            entity.stage_plan = Some(plan.clone());
        } else {
            entity.stage_runtime = StageRuntimeState::default();
            entity.stage_plan = None;
        }
        let has_plan = entity.stage_plan.is_some();
        if let Some(asm) = &entity.assembly {
            for p in &asm.parts {
                if p.engine.is_some() {
                    let mut st = EngineRuntimeState::default();
                    st.active = !has_plan;
                    entity.engine_states.insert(p.uid, st);
                }
                if p.parachute.is_some() {
                    entity.parachute_states.insert(p.uid, false);
                }
            }
        }
        if let Some(eng) = &entity.engine {
            if entity.engine_states.is_empty() {
                let mut st = EngineRuntimeState::default();
                st.active = !has_plan;
                let _ = eng;
                entity.engine_states.insert(0, st);
            }
        }
        Ok(entity)
    }
}