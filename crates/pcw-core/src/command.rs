//! Command Interface Layer (CIL): commands, queries, permission levels and audit records.
//! No CLR is embedded; the C ABI / protocol layer bind to these plain Rust enums.

use crate::math::{Quat, Vec3};
use crate::recorder::Recording;
use crate::scenario::Scenario;
use crate::state::{EntityId, HistoryConfig};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord, Hash)]
#[serde(rename_all = "snake_case")]
pub enum Permission {
    ReadOnly,
    Control,
    StateModify,
    Config,
}

impl Permission {
    pub fn as_str(&self) -> &'static str {
        match self {
            Permission::ReadOnly => "read_only",
            Permission::Control => "control",
            Permission::StateModify => "state_modify",
            Permission::Config => "config",
        }
    }
}

/// AI default: Control + ReadOnly. StateModify and Config require explicit human authorization.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PermissionSet {
    pub granted: BTreeSet<Permission>,
}

impl Default for PermissionSet {
    fn default() -> Self {
        let mut granted = BTreeSet::new();
        granted.insert(Permission::ReadOnly);
        granted.insert(Permission::Control);
        Self { granted }
    }
}

impl PermissionSet {
    pub fn contains(&self, p: Permission) -> bool {
        self.granted.contains(&p)
    }

    pub fn grant(&mut self, p: Permission, on: bool) {
        if on {
            self.granted.insert(p);
            if p == Permission::StateModify || p == Permission::Config {
                self.granted.insert(Permission::Control);
                self.granted.insert(Permission::ReadOnly);
            }
        } else if p != Permission::ReadOnly && p != Permission::Control {
            self.granted.remove(&p);
        }
    }

    pub fn names(&self) -> Vec<String> {
        self.granted.iter().map(|p| p.as_str().to_string()).collect()
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AuditEntry {
    pub seq: u64,
    pub tick: u64,
    pub source: String,
    pub action: String,
    pub permission: Permission,
    pub allowed: bool,
    #[serde(default)]
    pub detail: Option<String>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct AuditLog {
    pub entries: Vec<AuditEntry>,
    pub next_seq: u64,
    pub total_entries: u64,
}

impl AuditLog {
    pub fn record(
        &mut self,
        tick: u64,
        source: &str,
        action: &str,
        permission: Permission,
        allowed: bool,
        detail: Option<String>,
    ) -> u64 {
        if self.next_seq == 0 {
            self.next_seq = 1;
        }
        let seq = self.next_seq;
        self.next_seq += 1;
        self.total_entries += 1;
        self.entries.push(AuditEntry {
            seq,
            tick,
            source: source.to_string(),
            action: action.to_string(),
            permission,
            allowed,
            detail,
        });
        if self.entries.len() > 100_000 {
            let overflow = self.entries.len() - 100_000;
            self.entries.drain(0..overflow);
        }
        seq
    }
}

fn one_u64() -> u64 {
    1
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "command", rename_all = "snake_case")]
pub enum Command {
    /// Advance the simulation by a fixed number of base ticks (works while paused).
    Step {
        #[serde(default = "one_u64")]
        ticks: u64,
    },
    Pause,
    Resume,
    /// Change wall-clock-to-simulation speed ratio only; never changes dt or step sequence.
    SetTimeScale { scale: f64 },
    /// Load / replace the scenario. Requires Config and is rejected while a recording is active.
    LoadScenario { scenario: Box<Scenario> },
    /// Set pilot inputs (throttle 0..1, attitude commands -1..1).
    SendInput {
        entity: EntityId,
        #[serde(default)]
        throttle: Option<f64>,
        #[serde(default)]
        pitch: Option<f64>,
        #[serde(default)]
        yaw: Option<f64>,
        #[serde(default)]
        roll: Option<f64>,
    },
    /// Activate the next stage of the vessel's normalized stage_plan (idempotent when complete).
    ActivateNextStage {
        entity: EntityId,
    },
    /// Set an attitude target in the entity-local ENU frame (only when flight_control is enabled).
    SetAttitudeTarget {
        entity: EntityId,
        #[serde(default)]
        frame: Option<String>,
        azimuth_deg: f64,
        elevation_deg: f64,
        #[serde(default)]
        roll_deg: Option<f64>,
    },
    /// Direct physical state modification (requires StateModify, audited).
    SetState {
        entity: EntityId,
        #[serde(default)]
        pos: Option<Vec3>,
        #[serde(default)]
        vel: Option<Vec3>,
        #[serde(default)]
        mass: Option<f64>,
        #[serde(default)]
        attitude: Option<Quat>,
        #[serde(default)]
        ang_vel: Option<Vec3>,
    },
    /// Change step size / domain model config / history (requires Config; only before tick 1).
    Configure {
        #[serde(default)]
        dt_core: Option<f64>,
        #[serde(default)]
        domains: Option<BTreeMap<String, Value>>,
        #[serde(default)]
        history: Option<HistoryConfig>,
    },
    RecordStart {
        #[serde(default)]
        label: Option<String>,
        #[serde(default)]
        checkpoint_interval: Option<u64>,
    },
    RecordStop,
    Replay { recording: Box<Recording> },
    GrantPermission {
        permission: Permission,
        grant: bool,
        #[serde(default)]
        reason: String,
    },
    /// Schedule a tick-ordered event into the event queue.
    ScheduleEvent {
        tick: u64,
        kind: String,
        #[serde(default)]
        message: String,
        #[serde(default)]
        data: Value,
    },
}

impl Command {
    pub fn required_permission(&self) -> Permission {
        match self {
            Command::Step { .. }
            | Command::Pause
            | Command::Resume
            | Command::SetTimeScale { .. }
            | Command::SendInput { .. }
            | Command::RecordStart { .. }
            | Command::RecordStop
            | Command::ScheduleEvent { .. }
            | Command::ActivateNextStage { .. }
            | Command::SetAttitudeTarget { .. } => Permission::Control,
            Command::SetState { .. } | Command::Replay { .. } => Permission::StateModify,
            Command::LoadScenario { .. } | Command::Configure { .. } => Permission::Config,
            Command::GrantPermission { .. } => Permission::Config,
        }
    }

    pub fn name(&self) -> &'static str {
        match self {
            Command::Step { .. } => "step",
            Command::Pause => "pause",
            Command::Resume => "resume",
            Command::SetTimeScale { .. } => "set_time_scale",
            Command::LoadScenario { .. } => "load_scenario",
            Command::SendInput { .. } => "send_input",
            Command::SetState { .. } => "set_state",
            Command::Configure { .. } => "configure",
            Command::RecordStart { .. } => "record_start",
            Command::RecordStop => "record_stop",
            Command::Replay { .. } => "replay",
            Command::GrantPermission { .. } => "grant_permission",
            Command::ScheduleEvent { .. } => "schedule_event",
            Command::ActivateNextStage { .. } => "activate_next_stage",
            Command::SetAttitudeTarget { .. } => "set_attitude_target",
        }
    }

    /// Flow-control commands shape wall-clock pacing/recording only; they do not change physics
    /// state and are not replayed from the Recording command list.
    pub fn is_flow_control(&self) -> bool {
        matches!(
            self,
            Command::Step { .. }
                | Command::Pause
                | Command::Resume
                | Command::SetTimeScale { .. }
                | Command::RecordStart { .. }
                | Command::RecordStop
                | Command::Replay { .. }
                | Command::GrantPermission { .. }
        )
    }
}

fn default_full() -> String {
    "full".to_string()
}
fn default_limit() -> usize {
    100
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "query", rename_all = "snake_case")]
pub enum Query {
    /// Full entity state (all entities or one).
    State {
        #[serde(default)]
        entity: Option<EntityId>,
    },
    /// Derived quantities: orbital elements, speed, altitude, energy, aero diagnostics.
    Derived { entity: EntityId },
    Events {
        #[serde(default)]
        from_tick: Option<u64>,
        #[serde(default)]
        to_tick: Option<u64>,
        #[serde(default)]
        kind: Option<String>,
        #[serde(default)]
        entity: Option<EntityId>,
    },
    CausalChain { event_id: u64 },
    Snapshot {
        #[serde(default = "default_full")]
        kind: String,
    },
    History {
        #[serde(default)]
        from_tick: u64,
        #[serde(default)]
        to_tick: u64,
    },
    Telemetry,
    Audit {
        #[serde(default = "default_limit")]
        limit: usize,
    },
    Permissions,
    Capabilities,
    Recording,
    Models,
    /// Read-only built-in part catalog (PartDef facts for editors / UI rendering).
    PartCatalog,
    /// Read-only vessel design analysis (mass budget, thrust, TWR, ideal delta-v).
    CraftAnalysis { entity: EntityId },
    /// Read-only staged activation plan state for a vessel.
    StagePlan { entity: EntityId },
    /// v4 ECI trajectory history + two-body prediction for planet/orbit views.
    Trajectory {
        #[serde(default)]
        entity: Option<EntityId>,
        #[serde(default = "default_trajectory_history")]
        history_seconds: f64,
    },
}

fn default_trajectory_history() -> f64 {
    600.0
}

impl Query {
    pub fn name(&self) -> &'static str {
        match self {
            Query::State { .. } => "state",
            Query::Derived { .. } => "derived",
            Query::Events { .. } => "events",
            Query::CausalChain { .. } => "causal_chain",
            Query::Snapshot { .. } => "snapshot",
            Query::History { .. } => "history",
            Query::Telemetry => "telemetry",
            Query::Audit { .. } => "audit",
            Query::Permissions => "permissions",
            Query::Capabilities => "capabilities",
            Query::Recording => "recording",
            Query::Models => "models",
            Query::PartCatalog => "part_catalog",
            Query::CraftAnalysis { .. } => "craft_analysis",
            Query::StagePlan { .. } => "stage_plan",
            Query::Trajectory { .. } => "trajectory",
        }
    }
}