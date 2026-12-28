//! Simulation world container shared by domains, scheduler and protocol layer.

use crate::event::{EventLog, EventQueue};
use crate::frames::FrameGraph;
use crate::math::Vec3;
use crate::scheduler::TimeMode;
use crate::state::{Entity, EntityId, StateStore};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Diagnostics {
    /// Most recent aerodynamic heat flux per entity (W/m²), written by the atmosphere domain.
    pub heat_flux: BTreeMap<EntityId, f64>,
    /// Most recent dynamic pressure per entity (Pa).
    pub dynamic_pressure: BTreeMap<EntityId, f64>,
    /// Actual thrust magnitude produced by the propulsion domain on the most recent tick (N).
    #[serde(default)]
    pub thrust_n: BTreeMap<EntityId, f64>,
    /// Actual propellant mass flow rate on the most recent tick (kg/s).
    #[serde(default)]
    pub mass_flow_kg_s: BTreeMap<EntityId, f64>,
    /// Whether the propulsion domain produced thrust for the entity on the most recent tick.
    #[serde(default)]
    pub engine_active: BTreeMap<EntityId, bool>,
}

pub struct World {
    pub state: StateStore,
    pub frames: FrameGraph,
    pub events: EventLog,
    pub queue: EventQueue,
    pub tick: u64,
    pub dt_core: f64,
    pub time_mode: TimeMode,
    pub coord_time: f64,
    pub diag: Diagnostics,
    /// Net non-gravitational acceleration applied to each entity during the current tick.
    pub load_accel: BTreeMap<EntityId, Vec3>,
    /// Local coordinate origin rebasing threshold (m).
    pub rebase_threshold: f64,
}

impl World {
    pub fn new(frames: FrameGraph, dt_core: f64, time_mode: TimeMode, rebase_threshold: f64) -> Self {
        Self {
            state: StateStore::new(),
            frames,
            events: EventLog::new(),
            queue: EventQueue::new(),
            tick: 0,
            dt_core,
            time_mode,
            coord_time: 0.0,
            diag: Diagnostics::default(),
            load_accel: BTreeMap::new(),
            rebase_threshold,
        }
    }

    pub fn add_load_accel(&mut self, id: EntityId, a: Vec3) {
        *self.load_accel.entry(id).or_insert(Vec3::ZERO) += a;
    }

    pub fn emit(
        &mut self,
        kind: &str,
        source: &str,
        entity: Option<EntityId>,
        message: impl Into<String>,
        data: Value,
    ) -> u64 {
        let tick = self.tick;
        self.events
            .emit(tick, kind, source, entity, message, data, None)
    }

    pub fn emit_child(
        &mut self,
        kind: &str,
        source: &str,
        entity: Option<EntityId>,
        message: impl Into<String>,
        data: Value,
        parent: Option<u64>,
    ) -> u64 {
        let tick = self.tick;
        self.events
            .emit(tick, kind, source, entity, message, data, parent)
    }

    /// Spawn an entity; id 0 means "allocate a fresh id".
    pub fn spawn(&mut self, mut e: Entity) -> EntityId {
        if e.id == 0 {
            e.id = self.state.alloc_id();
        } else {
            self.state.next_id = self.state.next_id.max(e.id + 1);
        }
        e.spawn_tick = self.tick;
        let id = e.id;
        self.state.insert(e);
        id
    }

    /// Root-frame absolute position/velocity helpers.
    pub fn root_state(&self, e: &Entity) -> (Vec3, Vec3) {
        self.frames.transform_state(e.frame, self.frames.root, e.frame_pos(), e.body.vel)
    }
}