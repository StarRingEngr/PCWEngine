//! Event queue, event log and causal-chain records.

use crate::math::fnv1a64;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::cmp::Ordering;
use std::collections::BinaryHeap;

/// Stable event kind tags (string based so plugins can add their own without breaking the protocol).
pub mod kinds {
    pub const FRAME_SWITCH: &str = "FrameSwitch";
    pub const SPEED_CLAMPED: &str = "SpeedLimitClamped";
    pub const LOCAL_REBASE: &str = "LocalOriginRebase";
    pub const BUDGET_THROTTLED: &str = "BudgetThrottled";
    pub const ENGINE_IGNITION: &str = "EngineIgnition";
    pub const ENGINE_CUTOFF: &str = "EngineCutoff";
    pub const PROPELLANT_DEPLETED: &str = "PropellantDepleted";
    pub const PROPULSION_NOT_DEFINED: &str = "PropulsionNotDefined";
    pub const STAGE_ACTIVATED: &str = "StageActivated";
    pub const STAGE_PLAN_COMPLETED: &str = "StagePlanCompleted";
    pub const STAGE_ACTION_SKIPPED: &str = "StageActionSkipped";
    pub const PARACHUTE_DEPLOYED: &str = "ParachuteDeployed";
    pub const ATTITUDE_TARGET_REACHED: &str = "AttitudeTargetReached";
    pub const ATMOSPHERIC_HEATING: &str = "AtmosphericHeating";
    pub const OCEAN_ENTRY: &str = "OceanEntry";
    pub const OCEAN_EXIT: &str = "OceanExit";
    pub const GROUND_CONTACT: &str = "GroundContact";
    pub const GROUND_IMPACT: &str = "GroundImpact";
    pub const LANDED: &str = "Landed";
    pub const LIFTOFF: &str = "Liftoff";
    pub const THERMAL_OVERHEAT: &str = "ThermalOverheat";
    pub const STRUCTURAL_BREAKUP: &str = "StructuralBreakup";
    pub const COMPONENT_SEPARATED: &str = "ComponentSeparated";
    pub const PART_DAMAGED: &str = "PartDamaged";
    pub const PART_DESTROYED: &str = "PartDestroyed";
    pub const EXPLOSION: &str = "Explosion";
    /// v7: effective collision between two assemblies (or an assembly and the ground).
    pub const ASSEMBLY_COLLISION: &str = "AssemblyCollision";
    pub const SCHEDULED_EVENT: &str = "ScheduledEvent";
    pub const REPLAY_MISMATCH: &str = "ReplayMismatch";
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct SimEvent {
    pub id: u64,
    pub tick: u64,
    pub kind: String,
    pub source: String,
    pub entity: Option<u32>,
    pub message: String,
    #[serde(default)]
    pub data: Value,
    #[serde(default)]
    pub causal_parent: Option<u64>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EventLog {
    pub events: Vec<SimEvent>,
    pub next_id: u64,
    pub total_emitted: u64,
}

impl Default for EventLog {
    fn default() -> Self {
        Self {
            events: Vec::new(),
            next_id: 1,
            total_emitted: 0,
        }
    }
}

/// Maximum number of events retained in memory (causal history ring). Emitted count is still tracked.
pub const DEFAULT_EVENT_LOG_CAPACITY: usize = 200_000;

impl EventLog {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn emit(
        &mut self,
        tick: u64,
        kind: &str,
        source: &str,
        entity: Option<u32>,
        message: impl Into<String>,
        data: Value,
        causal_parent: Option<u64>,
    ) -> u64 {
        let id = self.next_id;
        self.next_id += 1;
        self.total_emitted += 1;
        self.events.push(SimEvent {
            id,
            tick,
            kind: kind.to_string(),
            source: source.to_string(),
            entity,
            message: message.into(),
            data,
            causal_parent,
        });
        if self.events.len() > DEFAULT_EVENT_LOG_CAPACITY {
            let overflow = self.events.len() - DEFAULT_EVENT_LOG_CAPACITY;
            self.events.drain(0..overflow);
        }
        id
    }

    pub fn query(
        &self,
        from_tick: Option<u64>,
        to_tick: Option<u64>,
        kind: Option<&str>,
        entity: Option<u32>,
    ) -> Vec<SimEvent> {
        self.events
            .iter()
            .filter(|e| {
                from_tick.map_or(true, |t| e.tick >= t)
                    && to_tick.map_or(true, |t| e.tick <= t)
                    && kind.map_or(true, |k| e.kind == k)
                    && entity.map_or(true, |en| e.entity == Some(en))
            })
            .cloned()
            .collect()
    }

    pub fn by_id(&self, id: u64) -> Option<&SimEvent> {
        self.events.iter().rev().find(|e| e.id == id)
    }

    /// Walk causal parents from an event id back to the root cause.
    pub fn causal_chain(&self, id: u64) -> Vec<SimEvent> {
        let mut chain = Vec::new();
        let mut cur = Some(id);
        let mut guard = 0;
        while let Some(cid) = cur {
            if guard > 1024 {
                break;
            }
            guard += 1;
            match self.by_id(cid) {
                Some(ev) => {
                    chain.push(ev.clone());
                    cur = ev.causal_parent;
                }
                None => break,
            }
        }
        chain
    }

    /// Deterministic hash over all retained events (id, tick, kind, source, entity, message, data).
    pub fn hash(&self) -> u64 {
        let mut h: u64 = 0xcbf29ce484222325;
        let mix = |h: &mut u64, s: &str| {
            *h ^= s.len() as u64;
            *h = h.wrapping_mul(0x100000001b3);
            for &b in s.as_bytes() {
                *h ^= b as u64;
                *h = h.wrapping_mul(0x100000001b3);
            }
        };
        for e in &self.events {
            h ^= e.id;
            h = h.wrapping_mul(0x100000001b3);
            h ^= e.tick;
            h = h.wrapping_mul(0x100000001b3);
            mix(&mut h, &e.kind);
            mix(&mut h, &e.source);
            h ^= e.entity.map_or(0, |x| x as u64 + 1);
            h = h.wrapping_mul(0x100000001b3);
            mix(&mut h, &e.message);
            mix(&mut h, &e.data.to_string());
            h ^= e.causal_parent.map_or(0, |x| x + 1);
            h = h.wrapping_mul(0x100000001b3);
        }
        h
    }

    pub fn hash_bytes_tail(&self) -> u64 {
        fnv1a64(json!(self.total_emitted).to_string().as_bytes())
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ScheduledEvent {
    pub tick: u64,
    pub seq: u64,
    pub kind: String,
    pub source: String,
    pub entity: Option<u32>,
    pub message: String,
    pub data: Value,
}

impl PartialEq for ScheduledEvent {
    fn eq(&self, other: &Self) -> bool {
        self.tick == other.tick && self.seq == other.seq
    }
}
impl Eq for ScheduledEvent {}

// Min-heap ordering: earliest tick first, then insertion sequence.
impl Ord for ScheduledEvent {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .tick
            .cmp(&self.tick)
            .then_with(|| other.seq.cmp(&self.seq))
    }
}
impl PartialOrd for ScheduledEvent {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Tick-ordered event queue for event-driven models (event points are inserted at exact ticks).
#[derive(Clone, Debug)]
pub struct EventQueue {
    heap: BinaryHeap<ScheduledEvent>,
    next_seq: u64,
}

impl Default for EventQueue {
    fn default() -> Self {
        Self {
            heap: BinaryHeap::new(),
            next_seq: 1,
        }
    }
}

impl EventQueue {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn schedule(
        &mut self,
        tick: u64,
        kind: &str,
        source: &str,
        entity: Option<u32>,
        message: impl Into<String>,
        data: Value,
    ) {
        let seq = self.next_seq;
        self.next_seq += 1;
        self.heap.push(ScheduledEvent {
            tick,
            seq,
            kind: kind.to_string(),
            source: source.to_string(),
            entity,
            message: message.into(),
            data,
        });
    }

    /// Pop all events due at or before `tick`, in deterministic (tick, seq) order.
    pub fn pop_due(&mut self, tick: u64) -> Vec<ScheduledEvent> {
        let mut out = Vec::new();
        while let Some(peek) = self.heap.peek() {
            if peek.tick <= tick {
                out.push(self.heap.pop().unwrap());
            } else {
                break;
            }
        }
        out
    }

    pub fn len(&self) -> usize {
        self.heap.len()
    }

    pub fn is_empty(&self) -> bool {
        self.heap.is_empty()
    }

    pub fn snapshot(&self) -> Vec<ScheduledEvent> {
        let mut v: Vec<ScheduledEvent> = self.heap.iter().cloned().collect();
        v.sort();
        v
    }
}