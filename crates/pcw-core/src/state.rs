//! Entity state store, snapshots (full / delta), sparse history and deterministic state hashing.

use crate::builder::{Assembly, AssemblyPart};
use crate::domain::propulsion::EngineSpec;
use crate::frames::{FrameGraph, FrameId};
use crate::math::{fnv1a64, Mat3, Quat, Vec3};
use crate::stage::{StageDef, StageRuntimeState};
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

/// Per-engine runtime state (gating, spool, gimbal, last diagnostics).
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct EngineRuntimeState {
    /// Stage gate: when a stage_plan exists, engines start inactive and only ignite via actions.
    #[serde(default)]
    pub active: bool,
    /// Current effective chamber-pressure / throttle fraction in [0,1].
    #[serde(default)]
    pub throttle_effective: f64,
    /// Actual TVC gimbal deflection about body +X (deg).
    #[serde(default)]
    pub gimbal_pitch_deg: f64,
    /// Actual TVC gimbal deflection about body +Y (deg).
    #[serde(default)]
    pub gimbal_yaw_deg: f64,
    #[serde(default)]
    pub gimbal_saturated: bool,
    /// Whether this engine produced positive thrust in the last propulsion step.
    #[serde(default)]
    pub producing_thrust: bool,
    #[serde(default)]
    pub last_throttle: f64,
    #[serde(default)]
    pub last_thrust_n: f64,
    #[serde(default)]
    pub last_mdot_kg_s: f64,
    #[serde(default)]
    pub last_chamber_pressure_pa: f64,
    #[serde(default)]
    pub last_exit_pressure_pa: f64,
    #[serde(default)]
    pub last_exit_velocity_m_s: f64,
    #[serde(default)]
    pub last_ambient_pressure_pa: f64,
}

/// Commanded attitude target expressed in the entity-local ENU frame.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AttitudeTargetState {
    pub frame: String,
    pub azimuth_deg: f64,
    pub elevation_deg: f64,
    pub roll_deg: f64,
    /// Target body->local_enu quaternion [w, x, y, z].
    pub quat_body_to_frame: [f64; 4],
}

impl Default for AttitudeTargetState {
    fn default() -> Self {
        // az=0, el=90 (zenith), roll=0: body -Z -> Up, body +X -> North, body +Y -> East.
        let s = std::f64::consts::FRAC_1_SQRT_2;
        Self {
            frame: "local_enu".to_string(),
            azimuth_deg: 0.0,
            elevation_deg: 90.0,
            roll_deg: 0.0,
            quat_body_to_frame: [0.0, s, s, 0.0],
        }
    }
}

/// Flight-control domain runtime state for an entity (presence means the new flight controller
/// is enabled for that entity; legacy scenarios leave this None and keep legacy behaviour).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FlightControlRuntimeState {
    pub target: AttitudeTargetState,
    #[serde(default)]
    pub attitude_error_deg: f64,
    #[serde(default)]
    pub gimbal_pitch_deg: f64,
    #[serde(default)]
    pub gimbal_yaw_deg: f64,
    #[serde(default)]
    pub gimbal_saturated: bool,
    #[serde(default)]
    pub rcs_saturated: bool,
    /// Actual RCS / reaction-wheel torque applied in body axes (N·m).
    #[serde(default)]
    pub rcs_torque_nm: Vec3,
    /// Integral of the limited body-frame attitude error (rad·s), for steady disturbance rejection.
    #[serde(default)]
    pub integral_error_rad_s: Vec3,
    /// Last estimated / applied TVC torque in body axes (N·m), diagnostics only.
    #[serde(default)]
    pub tvc_torque_nm: Vec3,
    /// Last aero force diagnostics (N) and CP offset (m) for reports.
    #[serde(default)]
    pub aero_torque_nm: Vec3,
    #[serde(default)]
    pub angle_of_attack_deg: f64,
    #[serde(default)]
    pub sideslip_deg: f64,
    #[serde(default)]
    pub center_of_pressure_z_m: f64,
}

impl Default for FlightControlRuntimeState {
    fn default() -> Self {
        Self {
            target: AttitudeTargetState::default(),
            attitude_error_deg: 90.0,
            gimbal_pitch_deg: 0.0,
            gimbal_yaw_deg: 0.0,
            gimbal_saturated: false,
            rcs_saturated: false,
            rcs_torque_nm: Vec3::ZERO,
            tvc_torque_nm: Vec3::ZERO,
            integral_error_rad_s: Vec3::ZERO,
            aero_torque_nm: Vec3::ZERO,
            angle_of_attack_deg: 0.0,
            sideslip_deg: 0.0,
            center_of_pressure_z_m: 0.0,
        }
    }
}

/// Per-part runtime inside a free / separated (non-primary) assembly (v7: full rigid-body part).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FreePartRuntime {
    pub uid: u32,
    pub def: String,
    pub name: String,
    pub hp: f64,
    pub max_hp: f64,
    pub destroyed: bool,
    pub dry_mass_kg: f64,
    pub propellant_mass_kg: f64,
    pub propellant_capacity_kg: f64,
    /// Part centre relative to this assembly's COM, in craft-local v4 axes (+X right, +Y up/nose).
    pub local_position_craft_m: Vec3,
    pub r_bottom_m: f64,
    pub r_top_m: f64,
    pub height_m: f64,
    /// v7: catalog kind / category (for UI part details and controller detection).
    #[serde(default)]
    pub kind: String,
    #[serde(default)]
    pub category: String,
    /// v7: current wet mass of this part (dry + propellant).
    #[serde(default)]
    pub mass_kg: f64,
    /// v7: legacy-body inertia tensor of this part about its own centre (kg m²).
    #[serde(default)]
    pub own_inertia: Mat3,
    /// v7: runtime connection endpoints (parent uid / parent node / own attachment node).
    #[serde(default)]
    pub parent_uid: Option<u32>,
    #[serde(default)]
    pub parent_node: Option<String>,
    #[serde(default)]
    pub attachment_node: Option<String>,
    /// v7: runway for future C-tier control hand-over (propellant/resource amount kept).
    #[serde(default)]
    pub extra_resources: BTreeMap<String, ResourceState>,
}

/// v7 full 6-DOF free / separated assembly (a connected component not containing the live
/// primary controller).  It is integrated as an independent rigid body with gravity, per-assembly
/// aerodynamic drag, ground contact and assembly-vs-assembly collision; it has no control authority
/// (no thrust, no attitude torque, no propellant burn, no automatic parachute deployment).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FreeAssemblyRuntime {
    pub id: u32,
    pub part_uids: Vec<u32>,
    pub mass_kg: f64,
    pub dry_mass_kg: f64,
    pub alive: bool,
    pub frame: FrameId,
    pub position_frame_m: Vec3,
    pub velocity_frame_m_s: Vec3,
    /// Reported craft-local -> local ENU attitude (same frame as Derived.attitude), updated each step.
    pub attitude: Quat,
    /// Legacy body -> frame orientation used to rotate part offsets into ECI/frame space.
    pub orientation_legacy: Quat,
    pub min_altitude_m: f64,
    pub on_ground: bool,
    pub contact_reported: bool,
    pub parts: Vec<FreePartRuntime>,
    /// Collision probe corners relative to the free assembly COM, in craft-local v4 axes.
    pub collision_offsets_craft_m: Vec<Vec3>,
    #[serde(default)]
    pub last_ground_event_tick: u64,
    // ---- v7 rigid-body state ----
    /// Angular velocity in legacy body axes (rad/s).
    #[serde(default)]
    pub ang_vel_body_rad_s: Vec3,
    /// Inertia tensor about the COM in legacy body axes (kg m²).
    #[serde(default)]
    pub inertia_body: Mat3,
    /// Runtime joints (legacy-body topology) between the remaining alive parts.
    #[serde(default)]
    pub joints: Vec<crate::builder::Joint>,
    /// Runtime connection edges belonging to this assembly.
    #[serde(default)]
    pub edges: Vec<crate::structural::ConnectionEdge>,
    /// Destructible part records removed from this assembly (history for the HP panel).
    #[serde(default)]
    pub destroyed_parts: Vec<DestroyedPartRecord>,
    /// Equivalent drag reference area (m²) and coefficient derived from alive part shapes.
    #[serde(default)]
    pub reference_area_m2: f64,
    #[serde(default)]
    pub drag_coefficient: f64,
    /// Whether this assembly contains a live primary controller (always false for free assemblies
    /// in v7; reserved for C-tier control hand-over).
    #[serde(default)]
    pub control_capable: bool,
    /// Debounce tick for AssemblyCollision ground events.
    #[serde(default)]
    pub last_collision_event_tick: u64,
    /// Consecutive ticks without ground contact (used to re-arm landing damage).
    #[serde(default)]
    pub airborne_ticks: u32,
}

/// v7 record of a destroyed part kept for Derived.parts[] / HP panel history.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct DestroyedPartRecord {
    pub uid: u32,
    pub def: String,
    pub name: String,
    pub max_hp: f64,
    pub hp: f64,
    pub destroyed: bool,
    /// Assembly id the part belonged to when it was destroyed.
    pub assembly_id_from: u32,
    pub cause: String,
    pub tick: u64,
    /// Craft-local position (v4 axes) at destroy time, for history/debug only.
    #[serde(default)]
    pub position_local_m: [f64; 3],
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
    /// Normative staged activation plan, when present (old packages/scenarios leave this None).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stage_plan: Option<Vec<StageDef>>,
    #[serde(default)]
    pub stage_runtime: StageRuntimeState,
    /// Per-engine runtime states keyed by part uid (uid 0 for legacy non-part engines).
    #[serde(default)]
    pub engine_states: BTreeMap<u32, EngineRuntimeState>,
    /// Parachute deployment flags keyed by part uid.
    #[serde(default)]
    pub parachute_states: BTreeMap<u32, bool>,
    /// Flight-control runtime state; Some only when the new flight_control domain is enabled.
    #[serde(default)]
    pub flight_control: Option<FlightControlRuntimeState>,
    /// v5 multi-assembly metadata: full craft parts (only populated when the craft contains
    /// more than one connected component; empty preserves legacy snapshots byte-for-byte).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub craft_parts: Vec<AssemblyPart>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub craft_assembly_ids: BTreeMap<u32, u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub primary_uid: Option<u32>,
    /// v5 free assemblies simulated as independent rigid bodies (v7: full 6-DOF).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub free_assemblies: Vec<FreeAssemblyRuntime>,
    /// v7 runtime connection edges (design graph + alive/broken runtime state, never written back).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub connection_edges: Vec<crate::structural::ConnectionEdge>,
    /// v7 destroyed-part records kept for Derived.parts[] history / HP panel.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub destroyed_parts: Vec<DestroyedPartRecord>,
    /// v7 next assembly id to allocate (monotonic, never reused within a run).
    #[serde(default)]
    pub next_assembly_id: u32,
    /// v7 per-pair collision event debounce ticks (key "a-b" sorted assembly ids).
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub collision_debounce: BTreeMap<String, u64>,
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
            stage_plan: None,
            stage_runtime: StageRuntimeState::default(),
            engine_states: BTreeMap::new(),
            parachute_states: BTreeMap::new(),
            flight_control: None,
            craft_parts: Vec::new(),
            craft_assembly_ids: BTreeMap::new(),
            primary_uid: None,
            free_assemblies: Vec::new(),
            connection_edges: Vec::new(),
            destroyed_parts: Vec::new(),
            next_assembly_id: 0,
            collision_debounce: BTreeMap::new(),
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
        if self.assembly.is_some() {
            self.refresh_assembly_mass_properties();
            return self.body.mass;
        }
        let m = self.body.dry_mass + self.resource_mass();
        self.body.set_total_mass(m);
        m
    }

    /// Refresh total/part mass, COM-relative part positions and the full inertia tensor after
    /// resource amounts changed in an assembly. No-op for point-like non-assembly entities.
    pub fn refresh_assembly_mass_properties(&mut self) {
        let Some(asm) = self.assembly.as_mut() else {
            return;
        };
        asm.refresh_mass_properties();
        let total_mass = asm.total_mass;
        let dry_mass = asm.dry_mass;
        let inertia = asm.inertia;
        let total_resources = asm.total_resources.clone();
        let engine_mount = asm
            .parts
            .iter()
            .find(|p| p.engine.is_some())
            .map(|p| p.pos_local + p.engine_pivot_offset);
        self.body.mass = total_mass.max(1e-9);
        self.body.dry_mass = dry_mass;
        self.body.inertia = inertia;
        self.body.inv_inertia = inertia
            .inverse()
            .unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0)));
        self.resources = total_resources;
        if let Some(m) = engine_mount {
            self.engine_mount = m;
        }
    }

    /// Total amount of a resource across assembly parts (or entity resource for legacy entities).
    pub fn available_resource(&self, kind: &str) -> f64 {
        if let Some(asm) = &self.assembly {
            asm.parts
                .iter()
                .filter_map(|p| p.resources.get(kind))
                .map(|r| r.amount.max(0.0))
                .sum()
        } else {
            self.resources
                .get(kind)
                .map(|r| r.amount.max(0.0))
                .unwrap_or(0.0)
        }
    }

    /// Consume up to `requested` units of a resource from assembly parts (deterministic uid order,
    /// with an optional preferred part first). Only mutates part/total amounts; callers that need
    /// updated mass properties should call `refresh_assembly_mass_properties` afterwards.
    pub fn consume_resource_limited(
        &mut self,
        kind: &str,
        requested: f64,
        preferred_uid: Option<u32>,
    ) -> f64 {
        if requested <= 0.0 || !requested.is_finite() {
            return 0.0;
        }
        let mut taken = 0.0;
        if let Some(asm) = self.assembly.as_mut() {
            let mut order: Vec<usize> = (0..asm.parts.len()).collect();
            if let Some(pref) = preferred_uid {
                if let Some(pos) = order.iter().position(|&i| asm.parts[i].uid == pref) {
                    order.remove(pos);
                    order.insert(0, pos);
                }
            }
            let mut remaining = requested;
            for idx in order {
                if remaining <= 0.0 {
                    break;
                }
                if let Some(r) = asm.parts[idx].resources.get_mut(kind) {
                    let t = remaining.min(r.amount.max(0.0));
                    r.amount -= t;
                    remaining -= t;
                    taken += t;
                }
            }
            if taken > 0.0 {
                if let Some(r) = self.resources.get_mut(kind) {
                    r.amount = (r.amount - taken).max(0.0);
                }
            }
        } else {
            if let Some(r) = self.resources.get_mut(kind) {
                let t = requested.min(r.amount.max(0.0));
                r.amount -= t;
                taken = t;
            }
        }
        taken
    }

    /// Consume up to `requested` units of resource `kind`; returns the amount actually consumed.
    /// Assembly consumption reduces per-part resources and refreshes mass distribution properties.
    pub fn consume_resource(&mut self, kind: &str, requested: f64) -> f64 {
        let taken = self.consume_resource_limited(kind, requested, None);
        if taken > 0.0 {
            if self.assembly.is_some() {
                self.refresh_assembly_mass_properties();
            } else {
                self.recompute_mass_from_resources();
            }
        }
        taken
    }

    pub fn parachute_deployed(&self, uid: u32) -> bool {
        *self.parachute_states.get(&uid).unwrap_or(&false)
    }

    /// v7: primary controller part uid (design primary_uid, else first controller/command part).
    pub fn primary_controller_uid(&self) -> Option<u32> {
        if let Some(uid) = self.primary_uid {
            return Some(uid);
        }
        self.assembly.as_ref().and_then(|a| {
            a.parts
                .iter()
                .find(|p| p.kind == "controller" || p.kind == "command" || p.def == "ctrl_uncrewed")
                .map(|p| p.uid)
        })
    }

    /// v7: true if the primary assembly still contains the live primary controller.
    pub fn primary_controller_alive(&self) -> bool {
        if self.tag_bool("controller_destroyed", false) {
            return false;
        }
        let Some(uid) = self.primary_controller_uid() else { return true };
        match &self.assembly {
            Some(a) => a
                .parts
                .iter()
                .any(|p| p.uid == uid && !p.destroyed && p.hp > 0.0),
            None => true,
        }
    }

    /// v7: id of the controlled assembly (only the primary component containing the live
    /// primary controller can be controlled; None when the controller was destroyed).
    pub fn controlled_assembly_id(&self) -> Option<u32> {
        if self.primary_controller_alive() {
            Some(0)
        } else {
            None
        }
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