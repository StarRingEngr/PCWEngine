//! Simulation world container shared by domains, scheduler and protocol layer.

use crate::domain::atmosphere::{
    density_at_altitude, pressure_at_altitude, SEA_LEVEL_PRESSURE_PA,
};
use crate::event::{EventLog, EventQueue};
use crate::frames::{FrameGraph, FrameId};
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
    /// Number of active rigid-body ground contact points on the most recent ground step (v3).
    #[serde(default)]
    pub ground_contact_count: BTreeMap<EntityId, usize>,
    /// Whether the entity was held by the launch clamp on the most recent ground step (v3).
    #[serde(default)]
    pub ground_clamped: BTreeMap<EntityId, bool>,
    /// Signed minimum clearance (m) between sampled rigid collision points and the surface on
    /// the most recent ground step (negative = penetration); v3 rigid-body diagnostics.
    #[serde(default)]
    pub ground_clearance_m: BTreeMap<EntityId, f64>,
}

/// Ambient atmosphere / body model derived from scenario configuration, shared by propulsion,
/// derived queries, CraftAnalysis and the flight-control / atmosphere domains.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AmbientModel {
    /// Atmosphere body frame (None -> use the entity's central body).
    pub body: Option<FrameId>,
    pub rho0: f64,
    pub scale_height: f64,
    pub top_altitude: f64,
    pub sea_level_pressure_pa: f64,
    /// True when the scenario explicitly configured an atmosphere domain.
    pub configured: bool,
}

impl Default for AmbientModel {
    fn default() -> Self {
        Self {
            body: None,
            rho0: 1.225,
            scale_height: 8500.0,
            top_altitude: 200_000.0,
            sea_level_pressure_pa: SEA_LEVEL_PRESSURE_PA,
            configured: false,
        }
    }
}

impl AmbientModel {
    pub fn pressure_at_altitude(&self, altitude_m: f64) -> f64 {
        pressure_at_altitude(
            self.sea_level_pressure_pa,
            self.scale_height,
            self.top_altitude,
            altitude_m,
        )
    }
    pub fn density_at_altitude(&self, altitude_m: f64) -> f64 {
        density_at_altitude(self.rho0, self.scale_height, self.top_altitude, altitude_m)
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct TrajectorySample {
    pub t: f64,
    /// Root-frame inertial position/velocity (m, m/s).
    pub pos_root: Vec3,
    pub vel_root: Vec3,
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
    /// Shared ambient atmosphere model built from scenario domains/frames.
    pub ambient: AmbientModel,
    /// v4 fixed-interval trajectory history per entity in root inertial coordinates.
    pub trajectory_history: BTreeMap<EntityId, Vec<TrajectorySample>>,
    /// Sampling interval for trajectory history (s).
    pub trajectory_sample_interval_s: f64,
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
            ambient: AmbientModel::default(),
            trajectory_history: BTreeMap::new(),
            trajectory_sample_interval_s: 0.25,
        }
    }

    /// Body frame used for altitude / ambient calculations of an entity.
    pub fn ambient_body_for(&self, e: &Entity) -> Option<FrameId> {
        self.ambient
            .body
            .or_else(|| self.frames.central_body(e.frame))
    }

    /// Altitude above the central/atmosphere body surface (m).
    pub fn entity_altitude(&self, e: &Entity) -> f64 {
        let Some(body_id) = self.ambient_body_for(e) else {
            return 0.0;
        };
        let Ok(body) = self.frames.get(body_id) else {
            return 0.0;
        };
        if body.radius <= 0.0 {
            return 0.0;
        }
        let (pb, _) =
            self.frames
                .transform_state(e.frame, body_id, e.frame_pos(), e.body.vel);
        pb.norm() - body.radius
    }

    /// Ambient atmospheric pressure at the entity's current altitude (Pa); 0 in vacuum.
    pub fn ambient_pressure(&self, e: &Entity) -> f64 {
        self.ambient.pressure_at_altitude(self.entity_altitude(e))
    }

    /// Ambient density at the entity's current altitude (kg/m³).
    pub fn ambient_density(&self, e: &Entity) -> f64 {
        self.ambient.density_at_altitude(self.entity_altitude(e))
    }

    /// Central body name (for CraftAnalysis.environment.body).
    pub fn environment_body_name(&self, e: &Entity) -> String {
        self.frames
            .central_body(e.frame)
            .or(self.ambient.body)
            .and_then(|id| self.frames.get(id).ok())
            .map(|n| n.name.clone())
            .unwrap_or_else(|| "unknown".to_string())
    }

    /// Surface gravity mu / r² of the central body (m/s²), fallback standard gravity.
    pub fn environment_surface_gravity(&self, e: &Entity) -> f64 {
        if let Some(id) = self.frames.central_body(e.frame).or(self.ambient.body) {
            if let Ok(n) = self.frames.get(id) {
                if n.radius > 0.0 && n.mu > 0.0 {
                    return n.mu / (n.radius * n.radius);
                }
            }
        }
        9.80665
    }

    pub fn sea_level_pressure_pa(&self) -> f64 {
        self.ambient.sea_level_pressure_pa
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

    /// Append a fixed-interval root-inertial trajectory sample for every live entity.
    pub fn record_trajectory_sample(&mut self) {
        let ids: Vec<EntityId> = self.state.entities.keys().copied().collect();
        let t = self.coord_time;
        let interval = self.trajectory_sample_interval_s.max(1e-6);
        for id in ids {
            let Some(e) = self.state.get(id) else { continue };
            let due = match self.trajectory_history.get(&id).and_then(|v| v.last()) {
                Some(last) => t - last.t >= interval - 1e-9,
                None => true,
            };
            if !due {
                continue;
            }
            let (pos_root, vel_root) = self.frames.transform_state(e.frame, self.frames.root, e.frame_pos(), e.body.vel);
            if !pos_root.is_finite() || !vel_root.is_finite() {
                continue;
            }
            let hist = self.trajectory_history.entry(id).or_default();
            hist.push(TrajectorySample { t, pos_root, vel_root });
            let max_len = 24_000usize;
            if hist.len() > max_len {
                let drop_n = hist.len() - max_len;
                hist.drain(0..drop_n);
            }
        }
    }

    /// Root-frame absolute position/velocity helpers.
    pub fn root_state(&self, e: &Entity) -> (Vec3, Vec3) {
        self.frames.transform_state(e.frame, self.frames.root, e.frame_pos(), e.body.vel)
    }
}