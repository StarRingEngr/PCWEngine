//! Structure domain: rigid assembly attitude control (RCS torque) and joint load / breakup events.

use crate::builder::{components, current_part_mass, Assembly, Joint};
use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::math::{clamp, Mat3, Vec3};
use crate::state::{Entity, EntityId, RigidBody};
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct StructureConfig {
    /// Angular acceleration authority per unit attitude command (rad/s²) about body X/Y/Z.
    pub rcs_ang_accel: Vec3,
    /// Dynamic amplification factor applied to joint load estimates.
    pub joint_load_factor: f64,
    pub max_angular_rate: f64,
    pub step_ticks: Option<u32>,
}

impl Default for StructureConfig {
    fn default() -> Self {
        Self {
            rcs_ang_accel: Vec3::new(0.05, 0.05, 0.05),
            joint_load_factor: 1.0,
            max_angular_rate: 5.0,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct StructureState {
    joints_broken_total: u64,
}

pub struct StructureModel {
    cfg: StructureConfig,
    interval: u32,
    state: StructureState,
}

impl StructureModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64) -> Result<Self, String> {
        let cfg: StructureConfig = serde_json::from_value(cfg_value.clone())
            .map_err(|e| format!("structure config: {e}"))?;
        if cfg.joint_load_factor < 0.0 || cfg.max_angular_rate <= 0.0 {
            return Err("structure: invalid configuration".to_string());
        }
        let interval = compute_interval(0.01, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            interval,
            state: StructureState::default(),
        })
    }
}

/// Mass of the side of a joint opposite to the net force application point (engine part).
fn loaded_side(asm: &Assembly, joint: &Joint, engine_uid: Option<u32>) -> BTreeSet<u32> {
    // Component containing joint.b with this joint removed.
    let mut adj: BTreeMap<u32, Vec<u32>> = BTreeMap::new();
    for p in &asm.parts {
        adj.entry(p.uid).or_default();
    }
    for j in &asm.joints {
        if j.a == joint.a && j.b == joint.b {
            continue;
        }
        adj.entry(j.a).or_default().push(j.b);
        adj.entry(j.b).or_default().push(j.a);
    }
    let mut comp_b: BTreeSet<u32> = BTreeSet::new();
    let mut stack = vec![joint.b];
    comp_b.insert(joint.b);
    while let Some(u) = stack.pop() {
        if let Some(ns) = adj.get(&u) {
            for &n in ns {
                if comp_b.insert(n) {
                    stack.push(n);
                }
            }
        }
    }
    let all: BTreeSet<u32> = asm.parts.iter().map(|p| p.uid).collect();
    let comp_a: BTreeSet<u32> = all.difference(&comp_b).copied().collect();
    match engine_uid {
        Some(e) => {
            if comp_b.contains(&e) {
                comp_a
            } else {
                comp_b
            }
        }
        None => {
            let mass_of = |c: &BTreeSet<u32>| -> f64 {
                asm.parts
                    .iter()
                    .filter(|p| c.contains(&p.uid))
                    .map(current_part_mass)
                    .sum()
            };
            if mass_of(&comp_a) <= mass_of(&comp_b) {
                comp_a
            } else {
                comp_b
            }
        }
    }
}

impl StructureModel {
    fn apply_rcs(&self, world: &mut World, dt: f64) {
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            let Some(e) = world.state.get_mut(id) else {
                continue;
            };
            // The new flight-control domain owns attitude actuation (TVC + RCS + aero) when enabled.
            if e.flight_control.is_some() {
                continue;
            }
            let p = clamp(e.control.pitch, -1.0, 1.0);
            let y = clamp(e.control.yaw, -1.0, 1.0);
            let r = clamp(e.control.roll, -1.0, 1.0);
            if p == 0.0 && y == 0.0 && r == 0.0 {
                continue;
            }
            let ang_acc = Vec3::new(
                p * self.cfg.rcs_ang_accel.x,
                y * self.cfg.rcs_ang_accel.y,
                r * self.cfg.rcs_ang_accel.z,
            );
            e.body.ang_vel += ang_acc * dt;
            let w = &mut e.body.ang_vel;
            w.x = clamp(w.x, -self.cfg.max_angular_rate, self.cfg.max_angular_rate);
            w.y = clamp(w.y, -self.cfg.max_angular_rate, self.cfg.max_angular_rate);
            w.z = clamp(w.z, -self.cfg.max_angular_rate, self.cfg.max_angular_rate);
        }
    }

    fn check_breakups(&mut self, world: &mut World) {
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        let mut spawned: Vec<Entity> = Vec::new();
        for id in ids {
            let Some(e) = world.state.get(id) else {
                continue;
            };
            let Some(asm) = e.assembly.clone() else {
                continue;
            };
            if asm.joints.is_empty() {
                continue;
            }
            let accel = world.load_accel.get(&id).copied().unwrap_or(Vec3::ZERO);
            let a_mag = accel.norm() * self.cfg.joint_load_factor;
            if a_mag < 0.0 || !a_mag.is_finite() {
                continue;
            }
            let engine_uid = asm.parts.iter().find(|p| p.engine.is_some()).map(|p| p.uid);
            let destroyed_uids: BTreeSet<u32> = asm
                .parts
                .iter()
                .filter(|p| p.destroyed || (p.hp <= 0.0 && p.max_hp > 0.0))
                .map(|p| p.uid)
                .collect();
            let mut broken_idx: Vec<usize> = Vec::new();
            for (ji, j) in asm.joints.iter().enumerate() {
                if destroyed_uids.contains(&j.a) || destroyed_uids.contains(&j.b) {
                    broken_idx.push(ji);
                    continue;
                }
                if a_mag <= 0.0 {
                    continue;
                }
                let side = loaded_side(&asm, j, engine_uid);
                let m_side: f64 = asm
                    .parts
                    .iter()
                    .filter(|p| side.contains(&p.uid))
                    .map(current_part_mass)
                    .sum();
                let load = m_side * a_mag;
                if load > j.break_force {
                    broken_idx.push(ji);
                }
            }
            if broken_idx.is_empty() {
                continue;
            }
            let broken_set: BTreeSet<usize> = broken_idx.iter().copied().collect();
            let surviving: Vec<Joint> = asm
                .joints
                .iter()
                .enumerate()
                .filter(|(i, _)| !broken_set.contains(i))
                .map(|(_, j)| j.clone())
                .collect();

            // Split the original entity into connected components; components that consist only
            // of destroyed (zero-mass) parts are not spawned as free debris.
            let raw_comps = components(&asm.parts, &surviving);
            let comp_mass = |c: &BTreeSet<u32>| -> f64 {
                asm.parts
                    .iter()
                    .filter(|p| c.contains(&p.uid))
                    .map(current_part_mass)
                    .sum()
            };
            let comps: Vec<BTreeSet<u32>> = raw_comps
                .into_iter()
                .filter(|c| comp_mass(c) > 1e-9)
                .collect();
            if comps.is_empty() {
                // Every part is destroyed (zero live mass): keep the wreck as inert debris
                // with no velocity and zero-mass guard tag, never as a free-flying body.
                if let Some(e) = world.state.get_mut(id) {
                    if let Some(a) = e.assembly.as_mut() {
                        a.joints = surviving;
                    }
                    e.body.vel = Vec3::ZERO;
                    e.body.ang_vel = Vec3::ZERO;
                    e.tags.insert("inert_debris".to_string(), "true".to_string());
                }
                self.state.joints_broken_total += broken_idx.len() as u64;
                continue;
            }
            if comps.len() <= 1 {
                // Remove the joints anyway; it did not actually separate live components.
                if let Some(e) = world.state.get_mut(id) {
                    if let Some(a) = e.assembly.as_mut() {
                        a.joints = surviving;
                    }
                }
                self.state.joints_broken_total += broken_idx.len() as u64;
                continue;
            }
            let orig = e.clone();
            let old_pos = orig.frame_pos();
            let old_vel = orig.body.vel;
            let att = orig.body.attitude;
            let w_body = orig.body.ang_vel;

            // Pick the heaviest component (tie: smallest first uid) to retain the original id.
            let mass_of = |c: &BTreeSet<u32>| -> f64 {
                asm.parts
                    .iter()
                    .filter(|p| c.contains(&p.uid))
                    .map(current_part_mass)
                    .sum()
            };
            let mut order: Vec<usize> = (0..comps.len()).collect();
            order.sort_by(|&ia, &ib| {
                mass_of(&comps[ib])
                    .partial_cmp(&mass_of(&comps[ia]))
                    .unwrap_or(std::cmp::Ordering::Equal)
                    .then_with(|| comps[ia].iter().next().cmp(&comps[ib].iter().next()))
            });
            let primary_ci = order[0];

            // COM offset of a component in old body coordinates.
            let comp_com = |c: &BTreeSet<u32>| -> Vec3 {
                let mut m_sum = 0.0;
                let mut acc = Vec3::ZERO;
                for p in &asm.parts {
                    if c.contains(&p.uid) {
                        let m = current_part_mass(p);
                        m_sum += m;
                        acc += p.pos_local * m;
                    }
                }
                if m_sum > 0.0 {
                    acc / m_sum
                } else {
                    Vec3::ZERO
                }
            };

            let make_entity = |comp: &BTreeSet<u32>, new_id: EntityId, kind: String| -> Entity {
                let new_asm = asm.subset(comp);
                let com = comp_com(comp);
                let pos = old_pos + att.rotate_vec(com);
                let vel = old_vel + att.rotate_vec(w_body.cross(com));
                let mut body = RigidBody {
                    pos,
                    vel,
                    attitude: att,
                    ang_vel: w_body,
                    mass: new_asm.total_mass,
                    inertia: new_asm.inertia,
                    inv_inertia: new_asm
                        .inertia
                        .inverse()
                        .unwrap_or(Mat3::from_diag(Vec3::splat(1.0))),
                    dry_mass: new_asm.dry_mass,
                };
                if body.mass <= 0.0 {
                    body.mass = 1e-6;
                }
                let (engine, mount) = match new_asm.engine_mount_and_spec() {
                    Some((spec, m)) => (Some(spec), m),
                    None => (None, Vec3::ZERO),
                };
                let mut ent = Entity::new(new_id, &orig.name, &kind, body);
                ent.frame = orig.frame;
                ent.local_anchor = Vec3::ZERO;
                ent.resources = new_asm.total_resources.clone();
                ent.engine = engine;
                ent.engine_mount = mount;
                ent.assembly = Some(new_asm);
                ent.tags = orig.tags.clone();
                // A broken-up vehicle loses control authority and launch clamping; every
                // surviving component becomes an independent free rigid body.
                ent.tags.insert("structure_failed".to_string(), "true".to_string());
                ent.tags.insert("launch_clamp".to_string(), "false".to_string());
                ent.tags.insert("in_ground_contact".to_string(), "false".to_string());
                ent.proper_time = orig.proper_time;
                ent.landed = false;
                ent.alive = true;
                ent
            };

            let mut new_ids = Vec::new();
            // Retained component replaces the original entity in place.
            let primary_comp = comps[primary_ci].clone();
            let rebuilt_primary = make_entity(&primary_comp, id, orig.kind.clone());
            if let Some(slot) = world.state.get_mut(id) {
                *slot = rebuilt_primary;
            }
            // Separated components become new entities.
            for (ci, comp) in comps.iter().enumerate() {
                if ci == primary_ci {
                    continue;
                }
                let new_id = world.state.alloc_id();
                let ent = make_entity(comp, new_id, "debris".to_string());
                new_ids.push((new_id, comp.clone()));
                spawned.push(ent);
            }
            self.state.joints_broken_total += broken_idx.len() as u64;
            let n_broken = broken_idx.len();
            let breakup_note = format!(
                "structure broke at {n_broken} joint(s); {} component(s)",
                comps.len()
            );
            let data = json!({
                "joints_broken": n_broken,
                "joint_indices": broken_idx,
                "components": comps.len(),
                "applied_load_accel_m_s2": a_mag,
                "separated_ids": new_ids.iter().map(|(i, _)| *i).collect::<Vec<_>>(),
            });
            // Emit after borrowing world.state mutably is done.
            let tick = world.tick;
            let ev_id = world.events.emit(
                tick,
                kinds::STRUCTURAL_BREAKUP,
                "structure",
                Some(id),
                breakup_note,
                data,
                None,
            );
            for (nid, comp) in &new_ids {
                let mass: f64 = asm
                    .parts
                    .iter()
                    .filter(|p| comp.contains(&p.uid))
                    .map(current_part_mass)
                    .sum();
                world.events.emit(
                    tick,
                    kinds::COMPONENT_SEPARATED,
                    "structure",
                    Some(*nid),
                    format!("component separated from entity {id}"),
                    json!({"parent_entity": id, "mass_kg": mass, "parts": comp.iter().copied().collect::<Vec<_>>()}),
                    Some(ev_id),
                );
            }
        }
        for ent in spawned {
            world.spawn(ent);
        }
    }
}

impl DomainModel for StructureModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "structure".to_string(),
            name: "Structure (rigid assembly + joints)".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.01,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#3".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "RCS torque authority, joint load estimate and breakup into sub-assemblies."
                .to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        self.apply_rcs(world, dt);
        self.check_breakups(world);
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state =
            serde_json::from_value(v.clone()).map_err(|e| format!("structure state: {e}"))?;
        Ok(())
    }
}