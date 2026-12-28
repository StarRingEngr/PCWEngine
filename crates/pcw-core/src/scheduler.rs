//! Fixed-step scheduler: tick accounting, wall-clock pacing, budget throttling and step digest.
//!
//! Hard rule: steps are never dropped. When compute is slower than the requested wall clock
//! rate, the wall-clock multiplier is reduced (or the run pauses); the physical step sequence
//! and dt values are untouched.

use crate::math::fnv1a64_update;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

impl Default for TimeMode {
    fn default() -> Self {
        TimeMode::SinglePlayer
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum TimeMode {
    /// Proper time + relativistic time dilation active.
    SinglePlayer,
    /// Coordinate time driven; time dilation off; only the speed limit v < c remains.
    Multiplayer,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SchedulerConfig {
    pub initial_time_scale: f64,
    pub min_time_scale: f64,
    /// Optional per-tick compute budget (microseconds); exceeding it halves the wall-clock rate.
    pub per_tick_budget_us: Option<f64>,
}

impl Default for SchedulerConfig {
    fn default() -> Self {
        Self {
            initial_time_scale: 1.0,
            min_time_scale: 1.0e-3,
            per_tick_budget_us: None,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Scheduler {
    pub cfg: SchedulerConfig,
    pub paused: bool,
    /// Requested wall-clock multiplier.
    pub requested_scale: f64,
    /// Effective wall-clock multiplier (may be reduced by budget throttling).
    pub time_scale: f64,
    pub executed_ticks: u64,
    /// Must always remain 0 (no step skipping allowed by design).
    pub dropped_ticks: u64,
    pub budget_overruns: u64,
    pub last_tick_wall_us: f64,
    pub max_tick_wall_us: f64,
    pub total_wall_us: f64,
    /// Digest of the physical step sequence: (tick, domain id, dt bits) for every domain step.
    pub step_digest: u64,
    pub domain_steps: BTreeMap<String, u64>,
}

impl Scheduler {
    pub fn new(cfg: SchedulerConfig) -> Self {
        let mut step_digest: u64 = 0xcbf29ce484222325;
        fnv1a64_update(&mut step_digest, b"PCWStepSequence/1");
        Self {
            requested_scale: cfg.initial_time_scale,
            time_scale: cfg.initial_time_scale,
            cfg,
            paused: false,
            executed_ticks: 0,
            dropped_ticks: 0,
            budget_overruns: 0,
            last_tick_wall_us: 0.0,
            max_tick_wall_us: 0.0,
            total_wall_us: 0.0,
            step_digest,
            domain_steps: BTreeMap::new(),
        }
    }

    pub fn set_time_scale(&mut self, scale: f64) -> Result<(), String> {
        if !(scale > 0.0) || !scale.is_finite() {
            return Err("time scale must be positive and finite".to_string());
        }
        self.requested_scale = scale;
        self.time_scale = scale;
        Ok(())
    }

    pub fn record_domain_step(&mut self, tick: u64, domain: &str, dt: f64) {
        *self.domain_steps.entry(domain.to_string()).or_insert(0) += 1;
        fnv1a64_update(&mut self.step_digest, &tick.to_le_bytes());
        fnv1a64_update(&mut self.step_digest, domain.as_bytes());
        fnv1a64_update(&mut self.step_digest, &dt.to_bits().to_le_bytes());
    }

    /// Record wall time of a completed tick and apply budget throttling if configured.
    /// Returns true when the budget was exceeded (rate reduced, tick still counted).
    pub fn note_tick_wall(&mut self, wall_us: f64) -> bool {
        self.executed_ticks += 1;
        self.last_tick_wall_us = wall_us;
        self.total_wall_us += wall_us;
        if wall_us > self.max_tick_wall_us {
            self.max_tick_wall_us = wall_us;
        }
        if let Some(budget) = self.cfg.per_tick_budget_us {
            if budget > 0.0 && wall_us > budget {
                self.budget_overruns += 1;
                self.time_scale = (self.time_scale * 0.5).max(self.cfg.min_time_scale);
                return true;
            }
        }
        false
    }

    /// Target wall-clock duration for one tick at the current effective rate (microseconds).
    pub fn target_tick_wall_us(&self, dt_core: f64) -> f64 {
        if self.time_scale > 0.0 {
            dt_core * 1.0e6 / self.time_scale
        } else {
            0.0
        }
    }

    pub fn coord_time(&self, tick: u64, dt_core: f64) -> f64 {
        tick as f64 * dt_core
    }
}