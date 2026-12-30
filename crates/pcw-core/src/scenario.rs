//! Scenario definition (frames, domains, entities, scripted commands) and instantiation helpers.

use crate::builder::{build_assembly, current_part_mass, PartCatalog, PartPlacement};
use crate::command::{Command, Permission};
use crate::domain::propulsion::EngineSpec;
use crate::frames::FrameGraph;
use crate::math::{Mat3, Quat, Vec3};
use crate::scheduler::TimeMode;
use crate::stage::{validate_stage_plan, StageDef, StageRuntimeState};
use crate::state::{
    EngineRuntimeState, Entity, FreeAssemblyRuntime, FreePartRuntime, HistoryConfig, ResourceState, RigidBody,
};
use crate::v4;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

fn default_root_name() -> String {
    "GalacticBarycenter".to_string()
}
fn one() -> f64 {
    1.0
}
fn default_kind() -> String {
    "vessel".to_string()
}
fn default_rebase() -> f64 {
    1.0e8
}
fn default_source() -> String {
    "scenario".to_string()
}
fn default_density() -> f64 {
    1.0
}
fn default_frame_kind() -> String {
    "planet".to_string()
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FrameDef {
    pub name: String,
    #[serde(default = "default_frame_kind")]
    pub kind: String,
    /// Parent body name; None attaches directly to the root frame.
    #[serde(default)]
    pub parent: Option<String>,
    pub mu: f64,
    #[serde(default)]
    pub radius: f64,
    #[serde(default)]
    pub soi_radius: f64,
    #[serde(default)]
    pub pos: Vec3,
    #[serde(default)]
    pub vel: Vec3,
    #[serde(default)]
    pub rotation_rate: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ResourceDef {
    pub amount: f64,
    /// 0 or missing => capacity = amount.
    #[serde(default)]
    pub capacity: f64,
    #[serde(default = "default_density")]
    pub density: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EntityDef {
    pub name: String,
    #[serde(default = "default_kind")]
    pub kind: String,
    pub frame: String,
    /// Physical position relative to the frame origin (m).
    #[serde(default)]
    pub pos: Vec3,
    #[serde(default)]
    pub vel: Vec3,
    #[serde(default)]
    pub attitude: Quat,
    #[serde(default)]
    pub ang_vel: Vec3,
    #[serde(default)]
    pub mass: Option<f64>,
    #[serde(default)]
    pub dry_mass: Option<f64>,
    #[serde(default)]
    pub inertia_diag: Option<Vec3>,
    #[serde(default)]
    pub resources: BTreeMap<String, ResourceDef>,
    /// Optional placed-part graph; when present the assembly aggregates mass/COM/inertia/resources.
    #[serde(default)]
    pub parts: Option<Vec<PartPlacement>>,
    /// v5 primary controller part uid (for multi-assembly crafts); None infers controller/first root.
    #[serde(default)]
    pub primary_uid: Option<u32>,
    #[serde(default)]
    pub engine: Option<EngineSpec>,
    /// Optional normative staged activation plan (same schema as craft.stage_plan[]).
    #[serde(default)]
    pub stage_plan: Option<Vec<StageDef>>,
    #[serde(default)]
    pub throttle: f64,
    #[serde(default)]
    pub tags: BTreeMap<String, String>,
    #[serde(default)]
    pub landed: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ScheduledCommand {
    pub tick: u64,
    #[serde(default = "default_source")]
    pub source: String,
    pub command: Command,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Scenario {
    pub name: String,
    #[serde(default)]
    pub description: String,
    /// Base fixed step (s).
    pub dt_core: f64,
    #[serde(default = "default_root_name")]
    pub root_name: String,
    #[serde(default)]
    pub root_mu: f64,
    #[serde(default)]
    pub time_mode: TimeMode,
    #[serde(default = "one")]
    pub initial_time_scale: f64,
    #[serde(default)]
    pub min_time_scale: Option<f64>,
    #[serde(default)]
    pub per_tick_budget_us: Option<f64>,
    #[serde(default)]
    pub seed: u64,
    #[serde(default = "default_rebase")]
    pub rebase_threshold: f64,
    #[serde(default)]
    pub history: HistoryConfig,
    /// Permissions explicitly granted by the human-authored scenario file.
    #[serde(default)]
    pub granted: Vec<Permission>,
    #[serde(default)]
    pub frames: Vec<FrameDef>,
    /// Domain id -> config object. Only listed, enabled domains are loaded.
    #[serde(default)]
    pub domains: BTreeMap<String, Value>,
    #[serde(default)]
    pub entities: Vec<EntityDef>,
    /// Scripted commands for headless `run` (tick-indexed).
    #[serde(default)]
    pub commands: Vec<ScheduledCommand>,
}

impl Default for Scenario {
    fn default() -> Self {
        Self {
            name: "unnamed".to_string(),
            description: String::new(),
            dt_core: 1.0,
            root_name: default_root_name(),
            root_mu: 0.0,
            time_mode: TimeMode::SinglePlayer,
            initial_time_scale: 1.0,
            min_time_scale: None,
            per_tick_budget_us: None,
            seed: 0,
            rebase_threshold: default_rebase(),
            history: HistoryConfig::default(),
            granted: Vec::new(),
            frames: Vec::new(),
            domains: BTreeMap::new(),
            entities: Vec::new(),
            commands: Vec::new(),
        }
    }
}

impl Scenario {
    pub fn validate(&self) -> Result<(), String> {
        if !(self.dt_core > 0.0) || !self.dt_core.is_finite() {
            return Err("scenario: dt_core must be positive and finite".to_string());
        }
        if !(self.initial_time_scale > 0.0) || !self.initial_time_scale.is_finite() {
            return Err("scenario: initial_time_scale must be positive".to_string());
        }
        if !(self.rebase_threshold > 0.0) {
            return Err("scenario: rebase_threshold must be positive".to_string());
        }
        if let Some(min) = self.min_time_scale {
            if !(min > 0.0) || min > self.initial_time_scale {
                return Err("scenario: min_time_scale must be in (0, initial_time_scale]".to_string());
            }
        }
        if self.name.is_empty() {
            return Err("scenario: name must not be empty".to_string());
        }
        Ok(())
    }

    pub fn build_frames(&self) -> Result<FrameGraph, String> {
        let mut fg = FrameGraph::new(&self.root_name);
        fg.set_root_gravity(self.root_mu);
        for f in &self.frames {
            let parent = match &f.parent {
                Some(p) => fg
                    .find_by_name(p)
                    .ok_or_else(|| format!("frame '{}' references unknown parent '{p}'", f.name))?,
                None => fg.root,
            };
            fg.add_body(
                parent,
                &f.name,
                &f.kind,
                f.mu,
                f.radius,
                f.soi_radius,
                f.pos,
                f.vel,
                f.rotation_rate,
            )?;
        }
        fg.validate()?;
        Ok(fg)
    }

    pub fn build_entity(
        &self,
        def: &EntityDef,
        id: u32,
        frames: &FrameGraph,
        catalog: &PartCatalog,
    ) -> Result<Entity, String> {
        let frame = frames
            .find_by_name(&def.frame)
            .ok_or_else(|| format!("entity '{}' references unknown frame '{}'", def.name, def.frame))?;
        if !def.pos.is_finite() || !def.vel.is_finite() {
            return Err(format!("entity '{}' has non-finite state", def.name));
        }
        let mut entity;
        if let Some(parts) = &def.parts {
            let mut full_asm = build_assembly(parts, catalog)
                .map_err(|e| format!("entity '{}': {e}", def.name))?;
            // Scenario-level engine override (legacy single-engine scenarios / tests): apply it
            // to the first engine part so the assembly remains the single source of truth.
            if let Some(eng) = &def.engine {
                if let Some(part) = full_asm.parts.iter_mut().find(|p| p.engine.is_some()) {
                    part.engine = Some(eng.clone());
                }
            }
            let n = parts.len();
            let uid_at = |i: usize| parts[i].uid.unwrap_or(i as u32);
            // v5 connected components (undirected) over the placement parent graph.
            let mut adj: Vec<Vec<usize>> = vec![Vec::new(); n];
            for (i, p) in parts.iter().enumerate() {
                if let Some(par) = p.parent {
                    if par >= n {
                        return Err(format!("entity '{}': part parent index out of range", def.name));
                    }
                    adj[i].push(par);
                    adj[par].push(i);
                }
            }
            let mut comp_of = vec![usize::MAX; n];
            let mut comps: Vec<Vec<usize>> = Vec::new();
            for start in 0..n {
                if comp_of[start] != usize::MAX { continue; }
                let ci = comps.len();
                let mut stack = vec![start];
                comp_of[start] = ci;
                let mut members = Vec::new();
                while let Some(cur) = stack.pop() {
                    members.push(cur);
                    for &nxt in &adj[cur] {
                        if comp_of[nxt] == usize::MAX {
                            comp_of[nxt] = ci;
                            stack.push(nxt);
                        }
                    }
                }
                comps.push(members);
            }
            let primary_uid = def
                .primary_uid
                .or_else(|| {
                    // Prefer a parentless ctrl_uncrewed / controller part, then any controller/root.
                    parts
                        .iter()
                        .enumerate()
                        .find(|(i, p)| p.parent.is_none() && full_asm.parts.get(*i).map(|x| x.def == "ctrl_uncrewed").unwrap_or(false))
                        .map(|(i, _)| uid_at(i))
                        .or_else(|| {
                            parts
                                .iter()
                                .enumerate()
                                .find(|(i, p)| p.parent.is_none() && full_asm.parts.get(*i).map(|x| x.kind == "controller" || x.kind == "command").unwrap_or(false))
                                .map(|(i, _)| uid_at(i))
                        })
                        .or_else(|| parts.iter().enumerate().find(|(_, p)| p.parent.is_none()).map(|(i, _)| uid_at(i)))
                })
                .ok_or_else(|| format!("entity '{}': parts have no root", def.name))?;
            let primary_idx = (0..n)
                .find(|&i| uid_at(i) == primary_uid)
                .ok_or_else(|| format!("entity '{}': primary_uid {primary_uid} not found in parts", def.name))?;
            let primary_ci = comp_of[primary_idx];
            // Stable assembly id ordering: primary component gets id 0, other components sorted by
            // minimum part uid ascending.
            let mut comp_order: Vec<(usize, u32)> = comps
                .iter()
                .enumerate()
                .filter(|(ci, _)| *ci != primary_ci)
                .map(|(ci, members)| {
                    let min_uid = members.iter().map(|&i| uid_at(i)).min().unwrap_or(0);
                    (ci, min_uid)
                })
                .collect();
            comp_order.sort_by_key(|&(_, min_uid)| min_uid);
            let mut comp_id: Vec<u32> = vec![0; comps.len()];
            comp_id[primary_ci] = 0;
            for (ord, (ci, _)) in comp_order.iter().enumerate() {
                comp_id[*ci] = (ord + 1) as u32;
            }
            let primary_keep: BTreeSet<u32> = comps[primary_ci].iter().map(|&i| uid_at(i)).collect();
            let craft_origin_legacy = parts[primary_idx]
                .position_local_m
                .map(v4::v4_to_legacy)
                .unwrap_or(parts[primary_idx].pos);
            full_asm.craft_origin_legacy = craft_origin_legacy;
            if full_asm.total_mass <= 0.0 {
                return Err(format!("entity '{}' assembly has zero mass", def.name));
            }
            let multi = comps.len() > 1;
            let asm = if multi {
                let mut sub = full_asm.subset(&primary_keep);
                sub.craft_origin_legacy = craft_origin_legacy;
                sub
            } else {
                full_asm.clone()
            };
            if asm.total_mass <= 0.0 {
                return Err(format!("entity '{}' primary assembly has zero mass", def.name));
            }
            let mut body = RigidBody::with_inertia(asm.total_mass, asm.dry_mass, asm.inertia);
            body.pos = def.pos;
            body.vel = def.vel;
            body.attitude = def.attitude.normalize();
            body.ang_vel = def.ang_vel;
            entity = Entity::new(id, &def.name, &def.kind, body);
            entity.resources = asm.total_resources.clone();
            if let Some(eng) = &def.engine {
                entity.engine = Some(eng.clone());
                entity.engine_mount = asm
                    .parts
                    .iter()
                    .find(|p| p.engine.is_some())
                    .map(|p| p.pos_local + p.engine_pivot_offset)
                    .unwrap_or(Vec3::ZERO);
            } else if let Some((spec, mount)) = asm.engine_mount_and_spec() {
                entity.engine = Some(spec);
                entity.engine_mount = mount;
            }
            entity.assembly = Some(asm);
            if multi {
                // Build the lightweight free assembly states from the full craft part graph.
                let part_by_uid: BTreeMap<u32, &crate::builder::AssemblyPart> =
                    full_asm.parts.iter().map(|p| (p.uid, p)).collect();
                let pos_legacy = |i: usize| -> Vec3 {
                    parts[i].position_local_m.map(v4::v4_to_legacy).unwrap_or(parts[i].pos)
                };
                let comp_mass_com = |members: &[usize]| -> (f64, Vec3) {
                    let mut msum = 0.0;
                    let mut wsum = Vec3::ZERO;
                    for &i in members {
                        let uid = uid_at(i);
                        let mass = part_by_uid.get(&uid).map(|p| current_part_mass(p)).unwrap_or(0.0);
                        msum += mass;
                        wsum += pos_legacy(i) * mass;
                    }
                    let com = if msum > 0.0 { wsum / msum } else { Vec3::ZERO };
                    (msum, com)
                };
                let (_primary_mass, primary_com_legacy) = comp_mass_com(&comps[primary_ci]);
                let mut map = BTreeMap::new();
                let mut free_states = Vec::new();
                for (ci, members) in comps.iter().enumerate() {
                    let aid = comp_id[ci];
                    for &i in members {
                        map.insert(uid_at(i), aid);
                    }
                    if ci == primary_ci { continue; }
                    let (_fmass, fcom_legacy) = comp_mass_com(members);
                    let offset_legacy = fcom_legacy - primary_com_legacy;
                    let world_pos = def.pos + def.attitude.normalize().rotate_vec(offset_legacy);
                    let fcom_v4 = v4::legacy_to_v4(fcom_legacy);
                    let mut part_states = Vec::new();
                    let mut offsets = Vec::new();
                    let mut dry_sum = 0.0;
                    let mut mass_sum = 0.0;
                    let mut uids = Vec::new();
                    for &i in members {
                        let uid = uid_at(i);
                        let Some(p) = part_by_uid.get(&uid).copied() else { continue };
                        let place_v4 = v4::legacy_to_v4(pos_legacy(i));
                        let local = place_v4 - fcom_v4;
                        let rmax = p.r_bottom_m.max(p.r_top_m).max(0.05);
                        let hh = (p.height_m.max(0.05)) * 0.5;
                        for &sx in &[-1.0_f64, 1.0] {
                            for &sy in &[-1.0_f64, 1.0] {
                                for &sz in &[-1.0_f64, 1.0] {
                                    offsets.push(local + Vec3::new(sx * rmax, sy * hh, sz * rmax));
                                }
                            }
                        }
                        let mut prop_mass = 0.0;
                        let mut prop_cap = 0.0;
                        for r in p.resources.values() {
                            if r.density > 0.0 {
                                prop_mass += r.amount.max(0.0) * r.density;
                                prop_cap += r.capacity.max(0.0) * r.density;
                            }
                        }
                        let cur_mass = current_part_mass(p);
                        mass_sum += cur_mass;
                        dry_sum += if p.destroyed { 0.0 } else { p.dry_mass };
                        uids.push(uid);
                        part_states.push(FreePartRuntime {
                            uid,
                            def: p.def.clone(),
                            name: p.name.clone(),
                            hp: p.hp,
                            max_hp: p.max_hp,
                            destroyed: p.destroyed,
                            dry_mass_kg: p.dry_mass,
                            propellant_mass_kg: prop_mass,
                            propellant_capacity_kg: prop_cap,
                            local_position_craft_m: local,
                            r_bottom_m: p.r_bottom_m,
                            r_top_m: p.r_top_m,
                            height_m: p.height_m,
                            kind: p.kind.clone(),
                            category: p.category.clone(),
                            mass_kg: cur_mass,
                            own_inertia: p.own_inertia,
                            parent_uid: p.parent_uid,
                            parent_node: p.parent_node.clone(),
                            attachment_node: p.attachment_node.clone(),
                            extra_resources: p.resources.clone(),
                        });
                    }
                    uids.sort_unstable();
                    let alive = part_states.iter().any(|p| !p.destroyed && p.hp > 0.0);
                    let member_keep: BTreeSet<u32> = uids.iter().copied().collect();
                    let fsub = full_asm.subset(&member_keep);
                    let fjoints: Vec<crate::builder::Joint> = full_asm
                        .joints
                        .iter()
                        .filter(|j| member_keep.contains(&j.a) && member_keep.contains(&j.b))
                        .cloned()
                        .collect();
                    let (ref_area, drag_cd) = crate::structural::free_drag_params(&part_states);
                    free_states.push(FreeAssemblyRuntime {
                        id: aid,
                        part_uids: uids,
                        mass_kg: mass_sum,
                        dry_mass_kg: dry_sum,
                        alive,
                        frame,
                        position_frame_m: world_pos,
                        velocity_frame_m_s: def.vel,
                        attitude: Quat::IDENTITY,
                        orientation_legacy: def.attitude.normalize(),
                        min_altitude_m: 0.0,
                        on_ground: false,
                        contact_reported: false,
                        parts: part_states,
                        collision_offsets_craft_m: offsets,
                        last_ground_event_tick: 0,
                        ang_vel_body_rad_s: def.ang_vel,
                        inertia_body: fsub.inertia,
                        joints: fjoints,
                        edges: Vec::new(),
                        destroyed_parts: Vec::new(),
                        reference_area_m2: ref_area,
                        drag_coefficient: drag_cd,
                        control_capable: false,
                        last_collision_event_tick: 0,
                        airborne_ticks: 0,
                    });
                }
                free_states.sort_by_key(|f| f.id);
                entity.next_assembly_id = free_states.iter().map(|f| f.id + 1).max().unwrap_or(1);
                entity.craft_parts = full_asm.parts.clone();
                entity.craft_assembly_ids = map;
                entity.primary_uid = Some(primary_uid);
                entity.free_assemblies = free_states;
                entity.connection_edges = crate::structural::edges_from_parts(&full_asm.parts);
            }
        } else {
            let mut resources = BTreeMap::new();
            let mut res_mass = 0.0;
            for (kind, rd) in &def.resources {
                if rd.amount < 0.0 || rd.density < 0.0 {
                    return Err(format!("entity '{}' resource '{kind}' invalid", def.name));
                }
                let cap = if rd.capacity > 0.0 { rd.capacity } else { rd.amount };
                res_mass += rd.amount * rd.density;
                resources.insert(
                    kind.clone(),
                    ResourceState {
                        kind: kind.clone(),
                        amount: rd.amount,
                        capacity: cap,
                        density: rd.density,
                    },
                );
            }
            let mass = match def.mass {
                Some(m) if m > 0.0 => m,
                Some(_) => return Err(format!("entity '{}' mass must be positive", def.name)),
                None => def.dry_mass.unwrap_or(100.0) + res_mass,
            };
            let dry = def.dry_mass.unwrap_or((mass - res_mass).max(0.0));
            let inertia = match def.inertia_diag {
                Some(d) => {
                    if d.x <= 0.0 || d.y <= 0.0 || d.z <= 0.0 {
                        return Err(format!("entity '{}' inertia_diag must be positive", def.name));
                    }
                    Mat3::from_diag(d)
                }
                None => Mat3::from_diag(Vec3::splat((mass * 0.01).max(1e-6))),
            };
            let mut body = RigidBody::with_inertia(mass, dry, inertia);
            body.pos = def.pos;
            body.vel = def.vel;
            body.attitude = def.attitude.normalize();
            body.ang_vel = def.ang_vel;
            entity = Entity::new(id, &def.name, &def.kind, body);
            entity.resources = resources;
            entity.engine = def.engine.clone();
        }
        entity.frame = frame;
        entity.local_anchor = Vec3::ZERO;
        entity.control.throttle = def.throttle.clamp(0.0, 1.0);
        entity.tags = def.tags.clone();
        if entity.connection_edges.is_empty() {
            if let Some(asm) = &entity.assembly {
                entity.connection_edges = crate::structural::edges_from_parts(&asm.parts);
            }
        }
        let ground_rigid = self
            .domains
            .get("ground")
            .and_then(|g| g.get("collision_model"))
            .and_then(|v| v.as_str())
            == Some("rigid_body");
        if ground_rigid {
            entity
                .tags
                .insert("ground_collision_model".to_string(), "rigid_body".to_string());
        }
        entity.landed = def.landed;
        entity.alive = true;

        // Runtime stage / engine / parachute state initialization.
        if let Some(plan) = &def.stage_plan {
            validate_stage_plan(&entity, plan)
                .map_err(|e| format!("entity '{}': {e}", def.name))?;
            entity.stage_runtime = StageRuntimeState::for_plan(Some(plan));
            entity.stage_plan = Some(plan.clone());
        } else {
            entity.stage_runtime = StageRuntimeState::default();
            entity.stage_plan = None;
        }
        let has_plan = entity.stage_plan.is_some();
        if let Some(asm) = &entity.assembly {
            for p in &asm.parts {
                if p.engine.is_some() {
                    let mut st = EngineRuntimeState::default();
                    st.active = !has_plan;
                    entity.engine_states.insert(p.uid, st);
                }
                if p.parachute.is_some() {
                    entity.parachute_states.insert(p.uid, false);
                }
            }
        }
        if let Some(eng) = &entity.engine {
            if entity.engine_states.is_empty() {
                let mut st = EngineRuntimeState::default();
                st.active = !has_plan;
                let _ = eng;
                entity.engine_states.insert(0, st);
            }
        }
        Ok(entity)
    }
}