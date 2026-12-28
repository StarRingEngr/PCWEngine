//! Entity state store, snapshots (full / delta), sparse history and deterministic state hashing.

use crate::builder::Assembly;
use crate::domain::propulsion::EngineSpec;
use crate::frames::{FrameGraph, FrameId};
use crate::math::{fnv1a64, Mat3, Quat, Vec3};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, VecDeque};

pub type EntityId = u32;

/// Control inputs sent by pilots / AI / scripted commands.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct ControlInput {
    /// Throttle 0..1.
    pub throttle: f64,
    /// Attitude command about body +X, -1..1.
    pub pitch: f64,
    /// Attitude command about body +Y, -1..1.
    pub yaw: f64,
    /// Attitude command about body +Z, -1..1.
    pub roll: f64,
}

impl Default for ControlInput {
    fn default() -> Self {
        Self {
            throttle: 0.0,
            pitch: 0.0,
            yaw: 0.0,
            roll: 0.0,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ResourceState {
    pub kind: String,
    /// Amount in resource units (kg for propellants, J for power). Mass = amount * density.
    pub amount: f64,
    pub capacity: f64,
    /// kg per unit amount (0 for massless resources such as electrical power).
    pub density: f64,
}

impl ResourceState {
    pub fn mass(&self) -> f64 {
        self.amount.max(0.0) * self.density
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RigidBody {
    /// Position relative to `local_anchor`, in dominant-frame inertial coordinates (m).
    pub pos: Vec3,
    pub vel: Vec3,
    /// Body-to-frame attitude quaternion.
    pub attitude: Quat,
    /// Angular velocity in body frame (rad/s).
    pub ang_vel: Vec3,
    /// Total mass (kg).
    pub mass: f64,
    /// Inertia tensor about COM in body frame (kg·m²).
    pub inertia: Mat3,
    pub inv_inertia: Mat3,
    /// Structural dry mass (kg) = total mass minus resource mass.
    pub dry_mass: f64,
}

impl RigidBody {
    pub fn point(mass: f64, dry_mass: f64) -> Self {
        let m = mass.max(1e-9);
        // Isotropic placeholder inertia for point-like entities; angular motion is irrelevant to translation.
        let inertia = Mat3::from_diag(Vec3::splat(m * 0.01));
        Self {
            pos: Vec3::ZERO,
            vel: Vec3::ZERO,
            attitude: Quat::IDENTITY,
            ang_vel: Vec3::ZERO,
            mass: m,
            inertia,
            inv_inertia: inertia.inverse().unwrap_or(Mat3::from_diag(Vec3::splat(1.0))),
            dry_mass,
        }
    }

    pub fn with_inertia(mass: f64, dry_mass: f64, inertia: Mat3) -> Self {
        let inv = inertia
            .inverse()
            .unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0)));
        Self {
            pos: Vec3::ZERO,
            vel: Vec3::ZERO,
            attitude: Quat::IDENTITY,
            ang_vel: Vec3::ZERO,
            mass,
            inertia,
            inv_inertia: inv,
            dry_mass,
        }
    }

    /// Change total mass (propellant burn / resource change), scaling inertia proportionally.
    pub fn set_total_mass(&mut self, new_mass: f64) {
        if new_mass > 0.0 && new_mass.is_finite() {
            if self.mass > 0.0 && (self.mass - new_mass).abs() > 0.0 {
                let f = new_mass / self.mass;
                self.inertia = self.inertia.scale(f);
                self.inv_inertia = self
                    .inertia
                    .inverse()
                    .unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0)));
            }
            self.mass = new_mass;
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Entity {
    pub id: EntityId,
    pub name: String,
    /// "vessel" | "debris" | "projectile" | "lander" | ...
    pub kind: String,
    pub body: RigidBody,
    /// Dominant reference frame.
    pub frame: FrameId,
    /// Local-origin rebasing anchor: physical position in frame = local_anchor + body.pos.
    pub local_anchor: Vec3,
    pub resources: BTreeMap<String, ResourceState>,
    pub control: ControlInput,
    #[serde(default)]
    pub engine: Option<EngineSpec>,
    /// Engine thrust line offset from COM in body frame (m).
    #[serde(default)]
    pub engine_mount: Vec3,
    #[serde(default)]
    pub assembly: Option<Assembly>,
    #[serde(default)]
    pub landed: bool,
    pub alive: bool,
    pub spawn_tick: u64,
    /// Entity proper time (single-player: accumulates time dilation; multiplayer: equals coord time).
    pub proper_time: f64,
    #[serde(default)]
    pub tags: BTreeMap<String, String>,
}

impl Entity {
    pub fn new(id: EntityId, name: &str, kind: &str, body: RigidBody) -> Self {
        Self {
            id,
            name: name.to_string(),
            kind: kind.to_string(),
            body,
            frame: 0,
            local_anchor: Vec3::ZERO,
            resources: BTreeMap::new(),
            control: ControlInput::default(),
            engine: None,
            engine_mount: Vec3::ZERO,
            assembly: None,
            landed: false,
            alive: true,
            spawn_tick: 0,
            proper_time: 0.0,
            tags: BTreeMap::new(),
        }
    }

    /// Physical position in the dominant frame (anchor + local position).
    pub fn frame_pos(&self) -> Vec3 {
        self.local_anchor + self.body.pos
    }

    pub fn set_frame_pos(&mut self, p: Vec3) {
        self.body.pos = p - self.local_anchor;
    }

    pub fn tag_f64(&self, key: &str, default: f64) -> f64 {
        self.tags
            .get(key)
            .and_then(|s| s.parse::<f64>().ok())
            .filter(|v| v.is_finite())
            .unwrap_or(default)
    }

    pub fn tag_bool(&self, key: &str, default: bool) -> bool {
        match self.tags.get(key).map(|s| s.as_str()) {
            Some("true") | Some("1") | Some("yes") => true,
            Some("false") | Some("0") | Some("no") => false,
            _ => default,
        }
    }

    pub fn resource_mass(&self) -> f64 {
        self.resources.values().map(|r| r.mass()).sum()
    }

    pub fn recompute_mass_from_resources(&mut self) -> f64 {
        let m = self.body.dry_mass + self.resource_mass();
        self.body.set_total_mass(m);
        m
    }

    /// Consume up to `requested` units of resource `kind`; returns the amount actually consumed.
    /// Mirrors the consumption into per-part runtime state so structural splitting stays consistent.
    pub fn consume_resource(&mut self, kind: &str, requested: f64) -> f64 {
        if requested <= 0.0 {
            return 0.0;
        }
        let taken = match self.resources.get_mut(kind) {
            Some(res) => {
                let t = requested.min(res.amount.max(0.0));
                res.amount -= t;
                t
            }
            None => 0.0,
        };
        if taken > 0.0 {
            if let Some(asm) = self.assembly.as_mut() {
                let mut remaining = taken;
                for part in asm.parts.iter_mut() {
                    if remaining <= 0.0 {
                        break;
                    }
                    if let Some(pr) = part.resources.get_mut(kind) {
                        let t = remaining.min(pr.amount.max(0.0));
                        pr.amount -= t;
                        remaining -= t;
                    }
                }
            }
            self.recompute_mass_from_resources();
        }
        taken
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct StateStore {
    pub entities: BTreeMap<EntityId, Entity>,
    pub next_id: EntityId,
}

impl StateStore {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn alloc_id(&mut self) -> EntityId {
        if self.next_id == 0 {
            self.next_id = 1;
        }
        let id = self.next_id;
        self.next_id += 1;
        id
    }

    pub fn insert(&mut self, e: Entity) {
        self.entities.insert(e.id, e);
    }

    pub fn get(&self, id: EntityId) -> Option<&Entity> {
        self.entities.get(&id)
    }

    pub fn get_mut(&mut self, id: EntityId) -> Option<&mut Entity> {
        self.entities.get_mut(&id)
    }

    pub fn remove(&mut self, id: EntityId) -> Option<Entity> {
        self.entities.remove(&id)
    }

    pub fn len(&self) -> usize {
        self.entities.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entities.is_empty()
    }

    pub fn ids(&self) -> Vec<EntityId> {
        self.entities.keys().copied().collect()
    }
}

/// Full state snapshot (physical state + configuration-derived frame graph + domain runtime state).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FullSnapshot {
    pub tick: u64,
    pub coord_time: f64,
    pub entities: Vec<Entity>,
    pub frames: FrameGraph,
    pub domain_states: BTreeMap<String, Value>,
    pub event_count: u64,
}

impl FullSnapshot {
    pub fn entity(&self, id: EntityId) -> Option<&Entity> {
        self.entities.iter().find(|e| e.id == id)
    }
}

/// Incremental snapshot: only added/changed entities plus removed ids.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct DeltaSnapshot {
    pub tick: u64,
    pub coord_time: f64,
    pub upsert: Vec<Entity>,
    pub removed: Vec<EntityId>,
    pub frames: FrameGraph,
    pub domain_states: BTreeMap<String, Value>,
}

impl DeltaSnapshot {
    pub fn apply_to(&self, state: &mut StateStore, domain_states: &mut BTreeMap<String, Value>) {
        for id in &self.removed {
            state.entities.remove(id);
        }
        for e in &self.upsert {
            state.next_id = state.next_id.max(e.id + 1);
            state.entities.insert(e.id, e.clone());
        }
        *domain_states = self.domain_states.clone();
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct HistoryConfig {
    pub enabled: bool,
    pub interval_ticks: u64,
    pub max_frames: usize,
}

impl Default for HistoryConfig {
    fn default() -> Self {
        Self {
            enabled: false,
            interval_ticks: 100,
            max_frames: 64,
        }
    }
}

/// Sparse history ring buffer, enabled on demand.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct SparseHistory {
    pub cfg: HistoryConfig,
    pub frames: VecDeque<FullSnapshot>,
}

impl SparseHistory {
    pub fn new(cfg: HistoryConfig) -> Self {
        Self {
            cfg,
            frames: VecDeque::new(),
        }
    }

    pub fn should_capture(&self, tick: u64) -> bool {
        self.cfg.enabled && self.cfg.interval_ticks > 0 && tick % self.cfg.interval_ticks == 0
    }

    pub fn capture(&mut self, snap: FullSnapshot) {
        let max = self.cfg.max_frames.max(1);
        while self.frames.len() >= max {
            self.frames.pop_front();
        }
        self.frames.push_back(snap);
    }

    /// Nearest retained frame at or before `tick`.
    pub fn at_or_before(&self, tick: u64) -> Option<&FullSnapshot> {
        self.frames.iter().rev().find(|f| f.tick <= tick)
    }

    pub fn len(&self) -> usize {
        self.frames.len()
    }

    pub fn is_empty(&self) -> bool {
        self.frames.is_empty()
    }
}

/// Simple delta helper: entities whose serialized state differs from the baseline plus removed ids.
pub fn diff_entities(
    baseline: &BTreeMap<EntityId, Entity>,
    current: &BTreeMap<EntityId, Entity>,
) -> (Vec<Entity>, Vec<EntityId>) {
    let mut upsert = Vec::new();
    for (id, e) in current {
        let changed = match baseline.get(id) {
            Some(old) => serde_json::to_string(old).ok() != serde_json::to_string(e).ok(),
            None => true,
        };
        if changed {
            upsert.push(e.clone());
        }
    }
    let removed: Vec<EntityId> = baseline
        .keys()
        .filter(|id| !current.contains_key(id))
        .copied()
        .collect();
    (upsert, removed)
}

#[derive(Serialize)]
struct CanonicalState<'a> {
    tick: u64,
    coord_time: f64,
    entities: Vec<&'a Entity>,
    frames: &'a FrameGraph,
    domain_states: &'a BTreeMap<String, Value>,
}

/// Deterministic state hash over tick, coordinate time, all entities (id order), frame graph
/// and domain states. Wall-clock pacing (time scale, budget throttles), audit logs and event
/// logs are intentionally excluded.
pub fn hash_state(
    tick: u64,
    coord_time: f64,
    entities: &BTreeMap<EntityId, Entity>,
    frames: &FrameGraph,
    domain_states: &BTreeMap<String, Value>,
) -> u64 {
    let canonical = CanonicalState {
        tick,
        coord_time,
        entities: entities.values().collect(),
        frames,
        domain_states,
    };
    match serde_json::to_vec(&canonical) {
        Ok(bytes) => fnv1a64(&bytes),
        Err(_) => 0,
    }
}

/// Check that assembler/state invariants hold for an entity with an assembly.
pub fn assembly_consistency(asm: &Assembly, entity: &Entity) -> Result<(), String> {
    let part_mass: f64 = asm.parts.iter().map(|p| p.mass).sum();
    if (asm.total_mass - part_mass).abs() > 1e-6 * asm.total_mass.abs().max(1.0) {
        return Err(format!("assembly total_mass mismatch: {} vs {}", asm.total_mass, part_mass));
    }
    let res_mass: f64 = entity.resources.values().map(|r| r.mass()).sum();
    let expect = entity.body.dry_mass + res_mass;
    if (entity.body.mass - expect).abs() > 1e-6 * expect.abs().max(1.0) {
        return Err(format!("entity mass mismatch: {} vs {}", entity.body.mass, expect));
    }
    Ok(())
}