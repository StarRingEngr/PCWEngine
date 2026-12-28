//! Recording, deterministic replay and checkpoint comparison.

use crate::command::{Command, PermissionSet};
use crate::scenario::Scenario;
use crate::simulation::Simulation;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const RECORDING_FORMAT: &str = "PCWRecording/1";

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Checkpoint {
    pub tick: u64,
    pub state_hash: u64,
    pub events_hash: u64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RecordedCommand {
    pub tick: u64,
    pub source: String,
    pub permissions: PermissionSet,
    pub command: Command,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Recording {
    pub format: String,
    pub label: String,
    pub scenario: Scenario,
    pub initial_permissions: PermissionSet,
    pub checkpoint_interval: u64,
    pub total_ticks: u64,
    pub commands: Vec<RecordedCommand>,
    pub checkpoints: Vec<Checkpoint>,
    pub final_hash: u64,
    pub final_events_hash: u64,
    pub ended: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct ReplayMismatch {
    pub tick: u64,
    pub state_expected: u64,
    pub state_actual: u64,
    pub events_expected: Option<u64>,
    pub events_actual: Option<u64>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ReplayReport {
    pub ok: bool,
    pub ticks_replayed: u64,
    pub checkpoints_compared: u64,
    pub commands_applied: u64,
    pub final_state_hash: u64,
    pub final_events_hash: u64,
    pub mismatches: Vec<ReplayMismatch>,
}

/// Replay a recording on a fresh simulation and compare state/event hashes at every checkpoint.
pub fn replay_recording(recording: &Recording) -> Result<ReplayReport, String> {
    if recording.format != RECORDING_FORMAT {
        return Err(format!(
            "unsupported recording format '{}' (expected '{RECORDING_FORMAT}')",
            recording.format
        ));
    }
    let mut sim = Simulation::new(&recording.scenario)?;
    sim.permissions = recording.initial_permissions.clone();
    let cp_map: BTreeMap<u64, &Checkpoint> =
        recording.checkpoints.iter().map(|c| (c.tick, c)).collect();
    let mut mismatches: Vec<ReplayMismatch> = Vec::new();
    let mut compared = 0u64;
    let mut cursor = 0usize;
    let mut commands_applied = 0u64;

    let mut check = |sim: &Simulation, tick: u64, compared: &mut u64| {
        if let Some(cp) = cp_map.get(&tick) {
            *compared += 1;
            let sh = sim.state_hash();
            let eh = sim.events_hash();
            if sh != cp.state_hash || eh != cp.events_hash {
                mismatches.push(ReplayMismatch {
                    tick,
                    state_expected: cp.state_hash,
                    state_actual: sh,
                    events_expected: Some(cp.events_hash),
                    events_actual: Some(eh),
                });
            }
        }
    };

    check(&sim, 0, &mut compared);

    while sim.world.tick < recording.total_ticks {
        let t = sim.world.tick;
        while cursor < recording.commands.len() && recording.commands[cursor].tick == t {
            let rc = &recording.commands[cursor];
            sim.permissions = rc.permissions.clone();
            let _ = sim.execute(&rc.source, rc.command.clone());
            commands_applied += 1;
            cursor += 1;
        }
        sim.step_one_tick()?;
        let nt = sim.world.tick;
        check(&sim, nt, &mut compared);
    }
    // Commands issued at the final tick (after the last step) still belong to the recorded state.
    let t_final = sim.world.tick;
    while cursor < recording.commands.len() && recording.commands[cursor].tick == t_final {
        let rc = &recording.commands[cursor];
        sim.permissions = rc.permissions.clone();
        let _ = sim.execute(&rc.source, rc.command.clone());
        commands_applied += 1;
        cursor += 1;
    }
    if cursor < recording.commands.len() {
        // Commands beyond the recorded horizon cannot be replayed.
        mismatches.push(ReplayMismatch {
            tick: recording.commands[cursor].tick,
            state_expected: recording.final_hash,
            state_actual: sim.state_hash(),
            events_expected: None,
            events_actual: None,
        });
    }
    let final_state_hash = sim.state_hash();
    let final_events_hash = sim.events_hash();
    if final_state_hash != recording.final_hash || final_events_hash != recording.final_events_hash {
        mismatches.push(ReplayMismatch {
            tick: sim.world.tick,
            state_expected: recording.final_hash,
            state_actual: final_state_hash,
            events_expected: Some(recording.final_events_hash),
            events_actual: Some(final_events_hash),
        });
    }
    Ok(ReplayReport {
        ok: mismatches.is_empty(),
        ticks_replayed: sim.world.tick,
        checkpoints_compared: compared,
        commands_applied,
        final_state_hash,
        final_events_hash,
        mismatches,
    })
}