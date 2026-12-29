//! Normative staged activation plan (`stage_plan`) types and runtime state machine helpers.
//!
//! Stage entries are ordered by contiguous `index` starting at 0. Actions reference part uids;
//! `ignite_engines` / `shutdown_engines` require engine parts, `deploy_parachute` requires
//! parachute parts, and the reserved `jettison` action is skipped with an explicit event.

use crate::event::kinds;
use crate::state::{Entity, EntityId};
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct StageAction {
    #[serde(rename = "type")]
    pub action_type: String,
    #[serde(default)]
    pub parts: Vec<u32>,
    #[serde(default)]
    pub label: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct StageDef {
    #[serde(default)]
    pub index: u32,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub actions: Vec<StageAction>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct StageRuntimeState {
    /// -1 before any stage has been activated, otherwise the last activated stage index.
    pub current_stage: i32,
    /// Next stage index to activate, or null when the plan is complete / legacy vessel.
    pub next_stage: Option<u32>,
    pub completed: bool,
}

impl Default for StageRuntimeState {
    fn default() -> Self {
        Self {
            current_stage: -1,
            next_stage: None,
            completed: true,
        }
    }
}

impl StageRuntimeState {
    pub fn for_plan(plan: Option<&Vec<StageDef>>) -> Self {
        match plan {
            Some(stages) if !stages.is_empty() => Self {
                current_stage: -1,
                next_stage: Some(stages[0].index),
                completed: false,
            },
            _ => Self::default(),
        }
    }
}

/// Validate a normalized stage plan against the entity assembly and catalog roles.
pub fn validate_stage_plan(e: &Entity, plan: &Vec<StageDef>) -> Result<(), String> {
    for (pos, stage) in plan.iter().enumerate() {
        if stage.index as usize != pos {
            return Err(format!(
                "stage_plan index {} at position {} is not contiguous from 0",
                stage.index, pos
            ));
        }
        for act in &stage.actions {
            match act.action_type.as_str() {
                "ignite_engines" | "shutdown_engines" => {
                    for uid in &act.parts {
                        let part = e
                            .assembly
                            .as_ref()
                            .and_then(|a| a.parts.iter().find(|p| p.uid == *uid))
                            .ok_or_else(|| {
                                format!(
                                    "stage {} action '{}' references unknown part uid {}",
                                    stage.index, act.action_type, uid
                                )
                            })?;
                        if part.engine.is_none() {
                            return Err(format!(
                                "stage {} action '{}' part uid {} is not an engine",
                                stage.index, act.action_type, uid
                            ));
                        }
                    }
                }
                "deploy_parachute" => {
                    for uid in &act.parts {
                        let part = e
                            .assembly
                            .as_ref()
                            .and_then(|a| a.parts.iter().find(|p| p.uid == *uid))
                            .ok_or_else(|| {
                                format!(
                                    "stage {} action 'deploy_parachute' references unknown part uid {}",
                                    stage.index, uid
                                )
                            })?;
                        if part.parachute.is_none() {
                            return Err(format!(
                                "stage {} action 'deploy_parachute' part uid {} is not a parachute",
                                stage.index, uid
                            ));
                        }
                    }
                }
                "jettison" => {
                    // Reserved for future physical separation; accepted and skipped at runtime.
                    for uid in &act.parts {
                        let exists = e
                            .assembly
                            .as_ref()
                            .map(|a| a.parts.iter().any(|p| p.uid == *uid))
                            .unwrap_or(false);
                        if !exists {
                            return Err(format!(
                                "stage {} action 'jettison' references unknown part uid {}",
                                stage.index, uid
                            ));
                        }
                    }
                }
                other => {
                    return Err(format!(
                        "stage {} has unknown action type '{}'",
                        stage.index, other
                    ));
                }
            }
        }
    }
    Ok(())
}

/// Execute the next stage's actions in order. Idempotent when no next stage exists.
pub fn activate_next_stage(world: &mut World, entity: EntityId) -> Result<Value, String> {
    let (plan, runtime, asm_parts) = {
        let e = world
            .state
            .get(entity)
            .ok_or_else(|| format!("entity {entity} does not exist"))?;
        let Some(plan) = e.stage_plan.clone() else {
            return Ok(json!({
                "entity": entity,
                "changed": false,
                "completed": true,
                "current_stage": e.stage_runtime.current_stage,
                "next_stage": Value::Null,
                "message": "no stage plan (legacy vessel): engine is driven directly by throttle"
            }));
        };
        (
            plan,
            e.stage_runtime.clone(),
            e.assembly
                .as_ref()
                .map(|a| a.parts.clone())
                .unwrap_or_default(),
        )
    };

    if runtime.completed || runtime.next_stage.is_none() {
        return Ok(json!({
            "entity": entity,
            "changed": false,
            "completed": true,
            "current_stage": runtime.current_stage,
            "next_stage": Value::Null,
            "message": "stage plan already completed"
        }));
    }

    let next_idx = runtime.next_stage.unwrap();
    let pos = plan
        .iter()
        .position(|s| s.index == next_idx)
        .ok_or_else(|| format!("stage_plan has no stage with index {next_idx}"))?;
    let stage = plan[pos].clone();

    // Execute actions against entity runtime state first, collecting events for ordered emission.
    let mut events: Vec<(String, String, Value)> = Vec::new();
    let changed = true;
    let mut skipped_actions = 0usize;
    {
        let e = world
            .state
            .get_mut(entity)
            .ok_or_else(|| format!("entity {entity} does not exist"))?;
        for act in &stage.actions {
            match act.action_type.as_str() {
                "ignite_engines" => {
                    for uid in &act.parts {
                        let st = e.engine_states.entry(*uid).or_default();
                        if !st.active {
                            st.active = true;
                        }
                    }
                }
                "shutdown_engines" => {
                    for uid in &act.parts {
                        let st = e.engine_states.entry(*uid).or_default();
                        let was_producing = st.producing_thrust;
                        let was_active = st.active;
                        st.active = false;
                        st.throttle_effective = 0.0;
                        st.last_throttle = 0.0;
                        st.last_thrust_n = 0.0;
                        st.last_mdot_kg_s = 0.0;
                        st.last_chamber_pressure_pa = 0.0;
                        st.last_exit_pressure_pa = 0.0;
                        st.producing_thrust = false;
                        if was_active || was_producing {
                        }
                        if was_producing {
                            let name = asm_parts
                                .iter()
                                .find(|p| p.uid == *uid)
                                .and_then(|p| p.engine.as_ref())
                                .map(|s| s.name.clone())
                                .unwrap_or_else(|| format!("engine-{uid}"));
                            events.push((
                                kinds::ENGINE_CUTOFF.to_string(),
                                format!("{name} cutoff"),
                                json!({
                                    "uid": uid,
                                    "engine": name,
                                    "reason": "stage_shutdown"
                                }),
                            ));
                        }
                    }
                }
                "deploy_parachute" => {
                    for uid in &act.parts {
                        let was = *e.parachute_states.get(uid).unwrap_or(&false);
                        if !was {
                            e.parachute_states.insert(*uid, true);
                            let (area, cd) = asm_parts
                                .iter()
                                .find(|p| p.uid == *uid)
                                .and_then(|p| p.parachute.as_ref())
                                .map(|c| (c.canopy_area_m2, c.drag_coefficient))
                                .unwrap_or((0.0, 0.0));
                            events.push((
                                kinds::PARACHUTE_DEPLOYED.to_string(),
                                format!("parachute {uid} deployed"),
                                json!({
                                    "uid": uid,
                                    "canopy_area_m2": area,
                                    "drag_coefficient": cd
                                }),
                            ));
                        }
                    }
                }
                "jettison" => {
                    skipped_actions += 1;
                    events.push((
                        kinds::STAGE_ACTION_SKIPPED.to_string(),
                        format!("stage {} action 'jettison' skipped", stage.index),
                        json!({
                            "stage": stage.index,
                            "action": "jettison",
                            "parts": act.parts,
                            "reason": "multi-body separation is not implemented in this version"
                        }),
                    ));
                }
                other => {
                    return Err(format!(
                        "stage {} contains unsupported action '{}'",
                        stage.index, other
                    ));
                }
            }
        }
        e.stage_runtime.current_stage = stage.index as i32;
        e.stage_runtime.next_stage = if pos + 1 < plan.len() {
            Some(plan[pos + 1].index)
        } else {
            None
        };
        e.stage_runtime.completed = e.stage_runtime.next_stage.is_none();
    }

    for (kind, message, data) in events {
        world.emit(&kind, "stage", Some(entity), message, data);
    }
    let actions_json: Vec<Value> = stage
        .actions
        .iter()
        .map(|a| {
            json!({
                "type": a.action_type,
                "parts": a.parts,
                "label": a.label
            })
        })
        .collect();
    world.emit(
        kinds::STAGE_ACTIVATED,
        "stage",
        Some(entity),
        format!("stage {} '{}' activated", stage.index, stage.name),
        json!({
            "stage": stage.index,
            "name": stage.name,
            "actions": actions_json,
            "skipped_actions": skipped_actions
        }),
    );

    let (current_stage, next_stage, completed, any_producing, thrust_sum, mdot_sum) = {
        let e = world.state.get(entity).unwrap();
        let any_producing = e.engine_states.values().any(|s| s.producing_thrust);
        let thrust_sum: f64 = e
            .engine_states
            .values()
            .filter(|s| s.producing_thrust)
            .map(|s| s.last_thrust_n)
            .sum();
        let mdot_sum: f64 = e
            .engine_states
            .values()
            .filter(|s| s.producing_thrust)
            .map(|s| s.last_mdot_kg_s)
            .sum();
        (
            e.stage_runtime.current_stage,
            e.stage_runtime.next_stage,
            e.stage_runtime.completed,
            any_producing,
            thrust_sum,
            mdot_sum,
        )
    };
    // Reflect an immediate shutdown in shared diagnostics before the next physics tick.
    world.diag.engine_active.insert(entity, any_producing);
    world.diag.thrust_n.insert(entity, thrust_sum);
    world.diag.mass_flow_kg_s.insert(entity, mdot_sum);
    if completed {
        world.emit(
            kinds::STAGE_PLAN_COMPLETED,
            "stage",
            Some(entity),
            "stage plan completed",
            json!({"stages": plan.len(), "completed": true}),
        );
    }

    Ok(json!({
        "entity": entity,
        "changed": changed,
        "completed": completed,
        "current_stage": current_stage,
        "next_stage": next_stage.map(Value::from).unwrap_or(Value::Null),
        "stage": stage.index,
        "name": stage.name,
        "skipped_actions": skipped_actions
    }))
}