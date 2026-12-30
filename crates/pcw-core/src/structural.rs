//! v7 structural damage, Plan-A breakup (part destroyed -> adjacent edges broken -> connected
//! components become independent 6-DOF rigid assemblies), multi-assembly rigid-body integration
//! (gravity, per-assembly aerodynamic drag, ground contact, sequential-impulse contact solve) and
//! deterministic assembly-vs-assembly collision.
//!
//! No UI / Qt / Python dependency: this module is pure core physics. All geometry (collision
//! shapes, reference areas) is derived here from the design part parameters so that the UI never
//! has to reproduce any physics.
//!
//! ## CollisionShape (documented contract)
//! Each alive part is approximated by a **tapered capsule**: a convex hull of two spheres placed
//! on the part's legacy body axis (+Z = tail/engine side, -Z = nose side):
//!   - top centre    = part_centre + Z * (-h/2 + r_top),    sphere radius r_top
//!   - bottom centre = part_centre + Z * (+h/2 - r_bottom), sphere radius r_bottom
//! where h = height_m and r_top / r_bottom are the catalogue frustum radii (engine nozzles use
//! their frustum r_bottom which already includes the bell radius).  Parts without parametric
//! geometry (legacy boxes) fall back to r = 0.5 * max(size.x, size.y), h = size.z.
//! This is a convex, analytic, rotation-invariant primitive: capsule-vs-capsule distance is exact
//! (segment-segment closest points + interpolated radii), which keeps narrow-phase collision
//! deterministic and cheap.  Two 8..12-gon ring convex hulls were evaluated and rejected in
//! favour of the analytic capsule because it gives continuous contact normals without SAT
//! edge-edge degeneracies.
//!
//! ## Aerodynamic drag
//! Reference area of an assembly = sum over alive parts of the frustum mean cross-section
//! `pi * ((r_top + r_bottom)/2)^2`; drag coefficient Cd = 1.0 (bluff-body cylinder/frustum).
//! Drag accelerates the assembly COM: a = -0.5 * rho(h) * Cd * A_ref * |v| * v / m.
//! Fragments therefore slow down individually according to their own geometry and mass.
//!
//! ## Control
//! Only assembly 0 containing the live primary controller is controlled.  Free / separated
//! assemblies never receive propulsion thrust, attitude torque, propellant burn or automatic
//! parachute deployment: the core's propulsion / flight-control domains only act on the entity
//! body, and sub-assemblies are integrated here without any control path.

use crate::builder::{current_part_mass, Assembly, AssemblyPart, Joint};
use crate::domain::ground::{assembly_root_pos, GroundConfig};
use crate::event::kinds;
use crate::math::{clamp, Mat3, Quat, Vec3};
use crate::state::{
    DestroyedPartRecord, Entity, EntityId, FreeAssemblyRuntime, FreePartRuntime, ResourceState,
};
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

// ------------------------------------------------------------------------------------- edges

/// Runtime connection edge projected read-only into `Derived.connections[]`.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct ConnectionEdge {
    pub edge_id: String,
    pub parent_uid: u32,
    pub parent_node: String,
    pub child_uid: u32,
    pub child_node: String,
    pub alive: bool,
    #[serde(default)]
    pub reason_broken: Option<String>,
}

/// Build runtime connection edges from the design part graph (parent/child attachment metadata).
pub fn edges_from_parts(parts: &[AssemblyPart]) -> Vec<ConnectionEdge> {
    let mut out = Vec::new();
    for p in parts {
        let Some(pu) = p.parent_uid else { continue };
        let parent_node = p.parent_node.clone().unwrap_or_else(|| "bottom".to_string());
        let child_node = p.attachment_node.clone().unwrap_or_else(|| "top".to_string());
        out.push(ConnectionEdge {
            edge_id: format!("{}.{}->{}.{}", pu, parent_node, p.uid, child_node),
            parent_uid: pu,
            parent_node,
            child_uid: p.uid,
            child_node,
            alive: true,
            reason_broken: None,
        });
    }
    out
}

// ------------------------------------------------------------------------------------- damage params

/// Damage / explosion parameters shared by every damage source (unified entry).
#[derive(Clone, Debug)]
pub struct DamageParams {
    pub damage_energy_per_hp_j: f64,
    pub explosion_energy_per_kg_j: f64,
    pub explosion_max_chain: u32,
    pub explosion_chain_interval_ticks: u64,
    pub damage_min_impact_speed_m_s: f64,
}

impl DamageParams {
    pub fn from_ground(cfg: &GroundConfig) -> Self {
        Self {
            damage_energy_per_hp_j: cfg.damage_energy_per_hp_j.max(1e-9),
            explosion_energy_per_kg_j: cfg.explosion_energy_per_kg_j.max(0.0),
            explosion_max_chain: cfg.explosion_max_chain.max(1),
            explosion_chain_interval_ticks: cfg.explosion_chain_interval_ticks,
            damage_min_impact_speed_m_s: cfg.damage_min_impact_speed_m_s,
        }
    }
}

impl DamageParams {
    /// Sensible defaults used when a scenario has no ground domain attached to free-assembly
    /// physics (matches GroundConfig::default()).
    pub fn defaults() -> Self {
        Self::from_ground(&GroundConfig::default())
    }
}

impl From<&GroundConfig> for DamageParams {
    fn from(c: &GroundConfig) -> Self {
        DamageParams::from_ground(c)
    }
}

// ------------------------------------------------------------------------------------- drag

/// Reference area (m²) and drag coefficient for a part list: sum of frustum mean cross-sections.
pub fn free_drag_params(parts: &[FreePartRuntime]) -> (f64, f64) {
    let mut area = 0.0;
    for p in parts {
        if p.destroyed || p.hp <= 0.0 {
            continue;
        }
        let r = 0.5 * (p.r_bottom_m.max(0.0) + p.r_top_m.max(0.0));
        let r = if r > 1e-4 { r } else { 0.5 };
        area += std::f64::consts::PI * r * r;
    }
    (area.max(0.05), 1.0)
}

/// Reference area (m²) for a primary assembly (alive parts only).
pub fn assembly_drag_area(asm: &Assembly) -> f64 {
    let mut area = 0.0;
    for p in &asm.parts {
        if p.destroyed || (p.hp <= 0.0 && p.max_hp > 0.0) {
            continue;
        }
        let r = 0.5 * (p.r_bottom_m.max(0.0) + p.r_top_m.max(0.0));
        let r = if r > 1e-4 { r } else { 0.5 * p.size.x.max(p.size.y).max(0.1) };
        area += std::f64::consts::PI * r * r;
    }
    area.max(0.05)
}

pub const ASSEMBLY_DRAG_CD: f64 = 1.0;

// ------------------------------------------------------------------------------------- breakup

fn alloc_assembly_id(e: &mut Entity) -> u32 {
    let existing_max = e
        .free_assemblies
        .iter()
        .map(|f| f.id)
        .chain(std::iter::once(0))
        .max()
        .unwrap_or(0);
    let next = e.next_assembly_id.max(existing_max + 1).max(1);
    e.next_assembly_id = next + 1;
    next
}

fn free_part_from_assembly_part(p: &AssemblyPart) -> FreePartRuntime {
    let mut prop_mass = 0.0;
    let mut prop_cap = 0.0;
    for r in p.resources.values() {
        if r.density > 0.0 {
            prop_mass += r.amount.max(0.0) * r.density;
            prop_cap += r.capacity.max(0.0) * r.density;
        }
    }
    FreePartRuntime {
        uid: p.uid,
        def: p.def.clone(),
        name: p.name.clone(),
        hp: p.hp,
        max_hp: p.max_hp,
        destroyed: p.destroyed,
        dry_mass_kg: p.dry_mass,
        propellant_mass_kg: prop_mass,
        propellant_capacity_kg: prop_cap,
        local_position_craft_m: crate::v4::legacy_to_v4(p.pos_local),
        r_bottom_m: p.r_bottom_m,
        r_top_m: p.r_top_m,
        height_m: p.height_m,
        kind: p.kind.clone(),
        category: p.category.clone(),
        mass_kg: current_part_mass(p),
        own_inertia: p.own_inertia,
        parent_uid: p.parent_uid,
        parent_node: p.parent_node.clone(),
        attachment_node: p.attachment_node.clone(),
        extra_resources: p.resources.clone(),
    }
}

/// Build a full 6-DOF free assembly from an already recentred `Assembly` subset.
pub fn free_assembly_from_subset(
    sub: &Assembly,
    aid: u32,
    frame: crate::frames::FrameId,
    position_frame_m: Vec3,
    velocity_frame_m_s: Vec3,
    orientation_legacy: Quat,
    ang_vel_body_rad_s: Vec3,
) -> FreeAssemblyRuntime {
    let parts: Vec<FreePartRuntime> = sub.parts.iter().map(free_part_from_assembly_part).collect();
    let part_uids: Vec<u32> = {
        let mut v: Vec<u32> = parts.iter().map(|p| p.uid).collect();
        v.sort_unstable();
        v
    };
    let (area, cd) = free_drag_params(&parts);
    let dry = parts
        .iter()
        .filter(|p| !p.destroyed && p.hp > 0.0)
        .map(|p| p.dry_mass_kg)
        .sum();
    FreeAssemblyRuntime {
        id: aid,
        part_uids,
        mass_kg: sub.total_mass,
        dry_mass_kg: dry,
        alive: parts.iter().any(|p| !p.destroyed && p.hp > 0.0),
        frame,
        position_frame_m,
        velocity_frame_m_s,
        attitude: crate::v4::attitude_legacy_to_v4(orientation_legacy),
        orientation_legacy,
        min_altitude_m: 0.0,
        on_ground: false,
        contact_reported: false,
        parts,
        collision_offsets_craft_m: Vec::new(),
        last_ground_event_tick: 0,
        ang_vel_body_rad_s,
        inertia_body: sub.inertia,
        joints: sub.joints.clone(),
        edges: Vec::new(),
        destroyed_parts: Vec::new(),
        reference_area_m2: area,
        drag_coefficient: cd,
        control_capable: false,
        last_collision_event_tick: 0,
        airborne_ticks: 0,
    }
}

/// Mass-weighted COM (legacy body axes) of `keep` parts in `asm` (old body coordinates).
fn subset_com(asm: &Assembly, keep: &BTreeSet<u32>) -> (f64, Vec3) {
    let mut m_sum = 0.0;
    let mut acc = Vec3::ZERO;
    for p in &asm.parts {
        if keep.contains(&p.uid) && !p.destroyed && p.hp > 0.0 {
            let m = current_part_mass(p);
            m_sum += m;
            acc += p.pos_local * m;
        }
    }
    if m_sum > 0.0 {
        (m_sum, acc / m_sum)
    } else {
        (0.0, Vec3::ZERO)
    }
}

fn broken_edge_jsons(edges: &mut [ConnectionEdge], destroyed: &BTreeSet<u32>, cause: &str) -> Vec<Value> {
    let mut out = Vec::new();
    for e in edges.iter_mut() {
        if e.alive && (destroyed.contains(&e.parent_uid) || destroyed.contains(&e.child_uid)) {
            e.alive = false;
            e.reason_broken = Some(cause.to_string());
            out.push(json!({
                "parent_uid": e.parent_uid,
                "parent_node": e.parent_node,
                "child_uid": e.child_uid,
                "child_node": e.child_node,
            }));
        }
    }
    out
}

/// Plan-A split of the PRIMARY assembly after one or more parts were destroyed:
///  1. remove destroyed parts from the primary assembly (recorded in `destroyed_parts`),
///  2. break every connection edge / joint adjacent to a destroyed part,
///  3. compute connected components over the remaining alive graph (`components`),
///  4. keep the component containing the live primary controller (else the heaviest) as
///     assembly 0 with strictly transformed COM kinematics,
///  5. every other component becomes a new independent free assembly with a fresh monotonic id,
///  6. emit StructuralBreakup (if >1 component) followed by ComponentSeparated per new component.
pub fn split_primary_destroyed_parts(world: &mut World, eid: EntityId, cause: &str) {
    let tick = world.tick;
    let Some(mut e) = world.state.remove(eid) else { return };
    let Some(asm_snapshot) = e.assembly.clone() else {
        world.state.insert(e);
        return;
    };
    let destroyed: Vec<AssemblyPart> = asm_snapshot
        .parts
        .iter()
        .filter(|p| p.destroyed || (p.hp <= 0.0 && p.max_hp > 0.0))
        .cloned()
        .collect();
    if destroyed.is_empty() {
        world.state.insert(e);
        return;
    }
    let destroyed_uids: BTreeSet<u32> = destroyed.iter().map(|p| p.uid).collect();
    let root_pos = assembly_root_pos(&asm_snapshot);
    let old_pos = e.frame_pos();
    let old_vel = e.body.vel;
    let att = e.body.attitude;
    let w_body = e.body.ang_vel;
    let frame = e.frame;

    // record destroyed parts
    for d in &destroyed {
        e.destroyed_parts.push(DestroyedPartRecord {
            uid: d.uid,
            def: d.def.clone(),
            name: d.name.clone(),
            max_hp: d.max_hp,
            hp: 0.0,
            destroyed: true,
            assembly_id_from: 0,
            cause: cause.to_string(),
            tick,
            position_local_m: crate::v4::legacy_to_v4(d.pos_local - root_pos).to_array(),
        });
    }
    let edges_broken = broken_edge_jsons(&mut e.connection_edges, &destroyed_uids, cause);

    let mut remaining = asm_snapshot;
    remaining.parts.retain(|p| !destroyed_uids.contains(&p.uid));
    remaining
        .joints
        .retain(|j| !destroyed_uids.contains(&j.a) && !destroyed_uids.contains(&j.b));

    if remaining.parts.is_empty() {
        // Nothing left of the primary assembly.
        remaining.refresh_mass_properties();
        e.assembly = Some(remaining);
        e.body.mass = 1e-6;
        e.body.vel = Vec3::ZERO;
        e.body.ang_vel = Vec3::ZERO;
        e.tags.insert("inert_primary".to_string(), "true".to_string());
        world.state.insert(e);
        return;
    }

    let comps = crate::builder::components(&remaining.parts, &remaining.joints);
    let primary_ctrl = e.primary_controller_uid();
    let ctrl_alive = primary_ctrl
        .map(|u| remaining.parts.iter().any(|p| p.uid == u && !p.destroyed && p.hp > 0.0))
        .unwrap_or(false);
    // Choose primary component: contains live primary controller, else heaviest (ties -> min uid).
    let mut primary_ci = 0usize;
    let mut best_mass = -1.0;
    for (ci, comp) in comps.iter().enumerate() {
        let (m, _) = subset_com(&remaining, comp);
        let has_ctrl = ctrl_alive && primary_ctrl.map(|u| comp.contains(&u)).unwrap_or(false);
        if has_ctrl {
            primary_ci = ci;
            break;
        }
        let min_uid = comp.iter().next().copied().unwrap_or(u32::MAX);
        let best_min = comps[primary_ci].iter().next().copied().unwrap_or(u32::MAX);
        if m > best_mass + 1e-9 || ((m - best_mass).abs() <= 1e-9 && min_uid < best_min) {
            best_mass = m;
            primary_ci = ci;
        }
    }

    let mut new_components_json: Vec<Value> = Vec::new();
    let mut separated: Vec<(u32, Vec<u32>, f64)> = Vec::new();
    let controlled = ctrl_alive && primary_ctrl.map(|u| comps[primary_ci].contains(&u)).unwrap_or(false);

    // --- primary component: strictly transformed COM kinematics ---
    {
        let keep = &comps[primary_ci];
        let (m_keep, com) = subset_com(&remaining, keep);
        let mut sub = remaining.subset(keep);
        sub.craft_origin_legacy = remaining.craft_origin_legacy;
        sub.refresh_mass_properties();
        let r_offset = att.rotate_vec(com);
        e.body.pos = old_pos + r_offset - e.local_anchor;
        e.body.vel = old_vel + att.rotate_vec(w_body.cross(com));
        e.body.ang_vel = w_body;
        e.body.attitude = att;
        e.body.mass = sub.total_mass.max(1e-9);
        e.body.dry_mass = sub.dry_mass;
        e.body.inertia = sub.inertia;
        e.body.inv_inertia = sub
            .inertia
            .inverse()
            .unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0)));
        e.resources = sub.total_resources.clone();
        // refresh engine mount / primary engine
        match sub.engine_mount_and_spec() {
            Some((spec, mount)) => {
                e.engine = Some(spec);
                e.engine_mount = mount;
            }
            None => {
                e.engine = None;
                e.engine_mount = Vec3::ZERO;
            }
        }
        // runtime engine/parachute state for removed parts is pruned
        let alive_uids: BTreeSet<u32> = sub.parts.iter().map(|p| p.uid).collect();
        e.engine_states.retain(|u, _| alive_uids.contains(u));
        e.parachute_states.retain(|u, _| alive_uids.contains(u));
        let _ = m_keep;
        e.assembly = Some(sub);
        if !controlled {
            e.tags.insert("controller_destroyed".to_string(), "true".to_string());
        }
        new_components_json.push(json!({
            "assembly_id": 0,
            "primary": true,
            "controlled": controlled,
            "part_uids": keep.iter().copied().collect::<Vec<u32>>(),
        }));
    }

    // --- other components become independent 6-DOF free assemblies ---
    for (ci, comp) in comps.iter().enumerate() {
        if ci == primary_ci {
            continue;
        }
        let (m_c, com) = subset_com(&remaining, comp);
        let mut sub = remaining.subset(comp);
        sub.craft_origin_legacy = remaining.craft_origin_legacy;
        let ref_component = &comps[ci];
        let (_, ref_com) = subset_com(&remaining, ref_component);
        let com = if (ref_com - com).norm() <= 1e-12 { com } else { ref_com };
        let pos = old_pos + att.rotate_vec(com);
        let vel = old_vel + att.rotate_vec(w_body.cross(com));
        let aid = alloc_assembly_id(&mut e);
        let mut f = free_assembly_from_subset(&sub, aid, frame, pos, vel, att, w_body);
        let (area, cd) = free_drag_params(&f.parts);
        f.reference_area_m2 = area;
        f.drag_coefficient = cd;
        let uids: Vec<u32> = comp.iter().copied().collect();
        separated.push((aid, uids.clone(), m_c));
        new_components_json.push(json!({
            "assembly_id": aid,
            "primary": false,
            "controlled": false,
            "part_uids": uids,
        }));
        e.free_assemblies.push(f);
    }

    world.state.insert(e);
    if comps.len() > 1 {
        let break_ev = world.emit(
            kinds::STRUCTURAL_BREAKUP,
            "structure",
            Some(eid),
            format!("assembly 0 split into {} components", comps.len()),
            json!({
                "source_assembly_id": 0,
                "removed_part_uid": destroyed.first().map(|p| p.uid),
                "removed_assembly_id": 0,
                "components": new_components_json,
                "edges_broken": edges_broken,
                "cause": cause,
            }),
        );
        for (aid, uids, mass) in separated {
            world.emit_child(
                kinds::COMPONENT_SEPARATED,
                "structure",
                Some(eid),
                format!("component {aid} separated with {} part(s)", uids.len()),
                json!({
                    "assembly_id": aid,
                    "from_assembly_id": 0,
                    "part_uids": uids,
                    "removed_part_uid": destroyed.first().map(|p| p.uid),
                    "cause": cause,
                    "mass_kg": mass,
                    "controlled": false,
                }),
                Some(break_ev),
            );
        }
    }
}

/// Recompute free assembly mass / COM / inertia from its alive parts and recentre part offsets.
fn refresh_free_mass_properties(f: &mut FreeAssemblyRuntime) {
    let mut m_sum = 0.0;
    let mut weighted = Vec3::ZERO;
    for p in f.parts.iter_mut() {
        if p.destroyed || p.hp <= 0.0 {
            p.mass_kg = 0.0;
            continue;
        }
        let m = p.dry_mass_kg + p.propellant_mass_kg.max(0.0);
        weighted += crate::v4::v4_to_legacy(p.local_position_craft_m) * m;
        m_sum += m;
    }
    let com = if m_sum > 0.0 { weighted / m_sum } else { Vec3::ZERO };
    let mut inertia = Mat3::ZERO;
    let mut dry = 0.0;
    for p in f.parts.iter_mut() {
        let m = if p.destroyed || p.hp <= 0.0 {
            p.mass_kg = 0.0;
            0.0
        } else {
            let m = p.dry_mass_kg + p.propellant_mass_kg.max(0.0);
            p.mass_kg = m;
            dry += p.dry_mass_kg;
            m
        };
        let d_legacy = crate::v4::v4_to_legacy(p.local_position_craft_m) - com;
        let d_v4 = crate::v4::legacy_to_v4(d_legacy);
        p.local_position_craft_m = d_v4;
        if m > 0.0 {
            inertia = inertia.add(&p.own_inertia);
            inertia.add_point_mass(m, d_legacy);
        }
    }
    if com.norm() > 0.0 {
        let shift = f.orientation_legacy.rotate_vec(com);
        f.position_frame_m += shift;
        let w_world = f.orientation_legacy.rotate_vec(f.ang_vel_body_rad_s);
        f.velocity_frame_m_s += w_world.cross(shift);
    }
    f.mass_kg = m_sum;
    f.dry_mass_kg = dry;
    f.inertia_body = inertia;
    let mut uids: Vec<u32> = f.parts.iter().map(|p| p.uid).collect();
    uids.sort_unstable();
    f.part_uids = uids;
    f.joints
        .retain(|j| f.parts.iter().any(|p| p.uid == j.a && !p.destroyed) && f.parts.iter().any(|p| p.uid == j.b && !p.destroyed));
    let (a, cd) = free_drag_params(&f.parts);
    f.reference_area_m2 = a;
    f.drag_coefficient = cd;
}

/// Split one free assembly (index in entity.free_assemblies) after its destroyed parts were
/// removed. Returns the StructuralBreakup / ComponentSeparated event JSON payloads to emit.
fn split_free_assembly(
    e: &mut Entity,
    fi: usize,
    destroyed_uids: &BTreeSet<u32>,
    cause: &str,
    tick: u64,
) -> Vec<(u32, u32, Vec<u32>, Vec<u32>, Value)> {
    let mut out = Vec::new();
    let Some(f) = e.free_assemblies.get(fi) else { return out };
    let aid = f.id;
    // record destroyed parts on the assembly
    let mut records = Vec::new();
    for p in &f.parts {
        if destroyed_uids.contains(&p.uid) {
            records.push(DestroyedPartRecord {
                uid: p.uid,
                def: p.def.clone(),
                name: p.name.clone(),
                max_hp: p.max_hp,
                hp: 0.0,
                destroyed: true,
                assembly_id_from: aid,
                cause: cause.to_string(),
                tick,
                position_local_m: p.local_position_craft_m.to_array(),
            });
        }
    }
    let edges_broken = broken_edge_jsons(&mut e.connection_edges, destroyed_uids, cause);
    let f = e.free_assemblies.get_mut(fi).unwrap();
    f.destroyed_parts.extend(records);
    f.parts.retain(|p| !destroyed_uids.contains(&p.uid));
    f.joints.retain(|j| !destroyed_uids.contains(&j.a) && !destroyed_uids.contains(&j.b));
    if f.parts.is_empty() {
        f.alive = false;
        f.mass_kg = 0.0;
        f.dry_mass_kg = 0.0;
        f.part_uids.clear();
        return out;
    }
    refresh_free_mass_properties(f);
    // components over remaining parts using builder::components on synthetic AssemblyParts
    let synth_parts: Vec<AssemblyPart> = f
        .parts
        .iter()
        .map(|p| AssemblyPart {
            uid: p.uid,
            def: p.def.clone(),
            name: p.name.clone(),
            category: p.category.clone(),
            pos_local: crate::v4::v4_to_legacy(p.local_position_craft_m),
            parent_uid: p.parent_uid,
            parent_node: p.parent_node.clone(),
            attachment_node: p.attachment_node.clone(),
            dry_mass: p.dry_mass_kg,
            mass: p.mass_kg,
            own_inertia: p.own_inertia,
            size: Vec3::new(
                p.r_bottom_m.max(p.r_top_m) * 2.0,
                p.r_bottom_m.max(p.r_top_m) * 2.0,
                p.height_m,
            ),
            aero: Default::default(),
            parachute: None,
            resources: p.extra_resources.clone(),
            engine: None,
            kind: p.kind.clone(),
            mvp_visible: false,
            r_bottom_m: p.r_bottom_m,
            r_top_m: p.r_top_m,
            height_m: p.height_m,
            color: String::new(),
            max_hp: p.max_hp,
            hp: p.hp,
            destroyed: p.destroyed,
            engine_geometry: None,
            engine_pivot_offset: Vec3::ZERO,
        })
        .collect();
    let comps = crate::builder::components(&synth_parts, &f.joints);
    if comps.len() <= 1 {
        return out;
    }
    // Keep component containing the lowest uid as this assembly's id; others get fresh ids.
    let mut order: Vec<usize> = (0..comps.len()).collect();
    order.sort_by_key(|&ci| comps[ci].iter().next().copied().unwrap_or(u32::MAX));
    let old_pos = f.position_frame_m;
    let old_vel = f.velocity_frame_m_s;
    let att = f.orientation_legacy;
    let w_body = f.ang_vel_body_rad_s;
    let frame = f.frame;
    let mut new_free: Vec<FreeAssemblyRuntime> = Vec::new();
    let mut components_json: Vec<Value> = Vec::new();
    let mut separated: Vec<(u32, Vec<u32>, f64)> = Vec::new();

    // Build per-component subsets from the old assembly frame; all part offsets in f are
    // relative to the old COM in legacy body axes.
    let old_asm = build_assembly_from_free(f);
    for (idx, &ci) in order.iter().enumerate() {
        let keep = &comps[ci];
        let (m_c, com) = subset_com(&old_asm, keep);
        let mut sub = old_asm.subset(keep);
        sub.refresh_mass_properties();
        let pos = old_pos + att.rotate_vec(com);
        let vel = old_vel + att.rotate_vec(w_body.cross(com));
        if idx == 0 {
            // keep this id in place
            let f_mut = &mut e.free_assemblies[fi];
            let mut rebuilt = free_assembly_from_subset(&sub, aid, frame, pos, vel, att, w_body);
            rebuilt.destroyed_parts = std::mem::take(&mut f_mut.destroyed_parts);
            rebuilt.contact_reported = f_mut.contact_reported;
            rebuilt.last_ground_event_tick = f_mut.last_ground_event_tick;
            rebuilt.last_collision_event_tick = f_mut.last_collision_event_tick;
            rebuilt.on_ground = false;
            *f_mut = rebuilt;
            components_json.push(json!({
                "assembly_id": aid, "primary": false, "controlled": false,
                "part_uids": keep.iter().copied().collect::<Vec<u32>>(),
            }));
        } else {
            let new_id = alloc_assembly_id(e);
            let rebuilt = free_assembly_from_subset(&sub, new_id, frame, pos, vel, att, w_body);
            components_json.push(json!({
                "assembly_id": new_id, "primary": false, "controlled": false,
                "part_uids": keep.iter().copied().collect::<Vec<u32>>(),
            }));
            separated.push((new_id, keep.iter().copied().collect(), m_c));
            new_free.push(rebuilt);
        }
    }
    e.free_assemblies.extend(new_free);
    e.free_assemblies[fi].last_collision_event_tick = tick;
    out.push((aid, aid, destroyed_uids.iter().copied().collect(), Vec::new(), json!({
        "source_assembly_id": aid,
        "removed_part_uid": destroyed_uids.iter().next().copied(),
        "removed_assembly_id": aid,
        "components": components_json,
        "edges_broken": edges_broken,
        "cause": cause,
        "__separated": separated.iter().map(|(id, uids, m)| json!({"assembly_id": id, "part_uids": uids, "mass_kg": m})).collect::<Vec<_>>(),
    })));
    out
}

/// Rebuild a temporary `Assembly` view over a free assembly's alive parts (recentred offsets are
/// already relative to its COM).
fn build_assembly_from_free(f: &FreeAssemblyRuntime) -> Assembly {
    let mut parts = Vec::new();
    let mut dry = 0.0;
    let mut total = 0.0;
    let mut res: BTreeMap<String, ResourceState> = BTreeMap::new();
    for p in &f.parts {
        if p.destroyed || p.hp <= 0.0 {
            continue;
        }
        let ap = AssemblyPart {
            uid: p.uid,
            def: p.def.clone(),
            name: p.name.clone(),
            category: p.category.clone(),
            pos_local: crate::v4::v4_to_legacy(p.local_position_craft_m),
            parent_uid: p.parent_uid,
            parent_node: p.parent_node.clone(),
            attachment_node: p.attachment_node.clone(),
            dry_mass: p.dry_mass_kg,
            mass: p.mass_kg,
            own_inertia: p.own_inertia,
            size: Vec3::new(
                p.r_bottom_m.max(p.r_top_m) * 2.0,
                p.r_bottom_m.max(p.r_top_m) * 2.0,
                p.height_m,
            ),
            aero: Default::default(),
            parachute: None,
            resources: p.extra_resources.clone(),
            engine: None,
            kind: p.kind.clone(),
            mvp_visible: false,
            r_bottom_m: p.r_bottom_m,
            r_top_m: p.r_top_m,
            height_m: p.height_m,
            color: String::new(),
            max_hp: p.max_hp,
            hp: p.hp,
            destroyed: p.destroyed,
            engine_geometry: None,
            engine_pivot_offset: Vec3::ZERO,
        };
        dry += p.dry_mass_kg;
        total += p.mass_kg;
        for (k, r) in &p.extra_resources {
            let agg = res.entry(k.clone()).or_insert(ResourceState {
                kind: k.clone(),
                amount: 0.0,
                capacity: 0.0,
                density: r.density,
            });
            agg.amount += r.amount;
            agg.capacity += r.capacity;
        }
        parts.push(ap);
    }
    let joints: Vec<Joint> = f
        .joints
        .iter()
        .filter(|j| parts.iter().any(|p| p.uid == j.a) && parts.iter().any(|p| p.uid == j.b))
        .cloned()
        .collect();
    Assembly {
        parts,
        joints,
        flow: Vec::new(),
        total_mass: total,
        dry_mass: dry,
        com_local: Vec3::ZERO,
        inertia: f.inertia_body,
        total_resources: res,
        craft_origin_legacy: Vec3::ZERO,
    }
}

// ------------------------------------------------------------------------------------- unified damage

struct PartView {
    def: String,
    hp: f64,
    max_hp: f64,
    destroyed: bool,
    pos_local: Vec3,
    root_pos: Vec3,
    remaining_prop: f64,
    res_like: bool,
}

fn find_part_view(e: &Entity, aid: u32, uid: u32) -> Option<PartView> {
    if aid == 0 {
        let asm = e.assembly.as_ref()?;
        let root_pos = assembly_root_pos(asm);
        let p = asm.parts.iter().find(|p| p.uid == uid)?;
        let remaining_prop = p
            .resources
            .values()
            .map(|r| r.amount.max(0.0) * r.density)
            .sum();
        Some(PartView {
            def: p.def.clone(),
            hp: p.hp,
            max_hp: p.max_hp,
            destroyed: p.destroyed,
            pos_local: p.pos_local,
            root_pos,
            remaining_prop,
            res_like: p.kind == "tank" || p.resources.values().any(|r| r.capacity > 0.0),
        })
    } else {
        let f = e.free_assemblies.iter().find(|f| f.id == aid)?;
        let p = f.parts.iter().find(|p| p.uid == uid)?;
        Some(PartView {
            def: p.def.clone(),
            hp: p.hp,
            max_hp: p.max_hp,
            destroyed: p.destroyed,
            pos_local: crate::v4::v4_to_legacy(p.local_position_craft_m),
            root_pos: Vec3::ZERO,
            remaining_prop: p.propellant_mass_kg.max(0.0),
            res_like: p.kind == "tank" || p.propellant_capacity_kg > 0.0 || p.kind == "engine",
        })
    }
}

fn set_part_hp_destroyed(e: &mut Entity, aid: u32, uid: u32, new_hp: f64, destroy: bool) -> (f64, bool) {
    if aid == 0 {
        if let Some(asm) = e.assembly.as_mut() {
            if let Some(p) = asm.parts.iter_mut().find(|p| p.uid == uid) {
                p.hp = new_hp;
                if destroy {
                    p.destroyed = true;
                    p.hp = 0.0;
                    for r in p.resources.values_mut() {
                        r.amount = 0.0;
                    }
                }
                return (p.hp, destroy);
            }
        }
    } else if let Some(f) = e.free_assemblies.iter_mut().find(|f| f.id == aid) {
        if let Some(p) = f.parts.iter_mut().find(|p| p.uid == uid) {
            p.hp = new_hp;
            if destroy {
                p.destroyed = true;
                p.hp = 0.0;
                p.propellant_mass_kg = 0.0;
                for r in p.extra_resources.values_mut() {
                    r.amount = 0.0;
                }
            }
            return (p.hp, destroy);
        }
    }
    (new_hp, destroy)
}

/// Unified damage entry (v7): applies HP damage to parts of ANY assembly of an entity, emits
/// `PartDamaged` / `PartDestroyed` / `Explosion`, applies radial blast damage + impulse to nearby
/// bodies, and finally runs Plan-A breakup for every assembly that lost a part.
///
/// Queue key: `(entity_id, assembly_id, part_uid)`; assembly 0 is the primary assembly, other ids
/// are free / separated sub-assemblies.  `frame_body` is the central body used for the radial
/// impulse frame conversion (pass the ground body node).  `chain` is the per-entity explosion
/// chain guard (owned by the caller domain).
pub fn apply_damage_queue(
    world: &mut World,
    chain: &mut BTreeMap<EntityId, (u32, u64)>,
    frame_body: &crate::frames::FrameNode,
    mut queue: BTreeMap<(EntityId, u32, u32), f64>,
    cause: &str,
    params: &DamageParams,
) {
    let mut touched: BTreeSet<(EntityId, u32)> = BTreeSet::new();
    let mut guard = 0usize;
    while !queue.is_empty() && guard < 512 {
        guard += 1;
        let Some(((eid, aid, uid), dmg)) = queue.iter().next().map(|(k, v)| (*k, *v)) else {
            break;
        };
        queue.remove(&(eid, aid, uid));
        if !dmg.is_finite() || dmg <= 0.0 {
            continue;
        }
        let Some(e_now) = world.state.get(eid).cloned() else { continue };
        let Some(view) = find_part_view(&e_now, aid, uid) else { continue };
        if view.destroyed || (view.hp <= 0.0 && view.max_hp > 0.0) {
            continue;
        }
        let old_hp = view.hp;
        let new_hp = (old_hp - dmg).max(0.0);
        let applied = old_hp - new_hp;
        let now_destroyed = new_hp <= 1e-9;
        let part_local = crate::v4::legacy_to_v4(view.pos_local - view.root_pos);
        let part_world = {
            let p_world = e_now.frame_pos() + e_now.body.attitude.rotate_vec(view.pos_local);
            let (pb, _) = world
                .frames
                .transform_state(e_now.frame, frame_body.id, p_world, Vec3::ZERO);
            pb
        };
        let mut remaining_prop = 0.0_f64;
        let mut exploded = false;
        let mut explosion_radius = 0.0_f64;
        let mut explosion_energy = 0.0_f64;
        let mut explosion_impulse = 0.0_f64;
        if let Some(e_mut) = world.state.get_mut(eid) {
            let _ = set_part_hp_destroyed(e_mut, aid, uid, new_hp, now_destroyed);
            if now_destroyed {
                remaining_prop = view.remaining_prop.max(0.0);
            }
        }
        touched.insert((eid, aid));
        if applied > 1e-9 {
            let mut data = json!({
                "uid": uid,
                "def": view.def,
                "hp": new_hp,
                "max_hp": view.max_hp,
                "damage": applied,
                "cause": cause,
                "assembly_id": aid,
            });
            if aid != 0 {
                if let Some(obj) = data.as_object_mut() {
                    obj.insert("free_assembly".to_string(), json!(true));
                }
            }
            world.emit(
                kinds::PART_DAMAGED,
                "ground",
                Some(eid),
                format!("part uid {uid} ({}) damaged", view.def),
                data,
            );
        }
        if !now_destroyed {
            continue;
        }
        {
            let mut data = json!({
                "uid": uid,
                "def": view.def,
                "cause": cause,
                "position_local_m": part_local.to_array(),
                "assembly_id": aid,
                "hp": 0.0,
                "max_hp": view.max_hp,
            });
            if aid != 0 {
                if let Some(obj) = data.as_object_mut() {
                    obj.insert("free_assembly".to_string(), json!(true));
                }
            }
            world.emit(
                kinds::PART_DESTROYED,
                "ground",
                Some(eid),
                format!("part uid {uid} ({}) destroyed", view.def),
                data,
            );
        }
        let chain_key = eid;
        let ch = chain.get(&chain_key).copied().unwrap_or((0, 0));
        let tick = world.tick;
        let allowed = remaining_prop > 1e-6
            && view.res_like
            && ch.0 < params.explosion_max_chain
            && (ch.0 == 0 || tick.saturating_sub(ch.1) >= params.explosion_chain_interval_ticks);
        if allowed {
            explosion_energy = (remaining_prop * params.explosion_energy_per_kg_j).max(0.0);
            if explosion_energy.is_finite() && explosion_energy > 0.0 {
                explosion_radius = (2.0 * (explosion_energy / 1.0e6).powf(1.0 / 3.0)).clamp(0.5, 500.0);
                explosion_impulse = (6.0e-5 * (2.0 * remaining_prop * explosion_energy).sqrt()).max(0.0);
                if explosion_impulse.is_finite() {
                    exploded = true;
                }
            }
            chain.insert(chain_key, (ch.0 + 1, tick));
        }
        if !exploded {
            continue;
        }
        let mut exp_data = json!({
            "uid": uid,
            "def": view.def,
            "assembly_id": aid,
            "position_local_m": part_local.to_array(),
            "radius_m": explosion_radius,
            "propellant_mass_kg": remaining_prop,
            "energy_j": explosion_energy,
            "blast_impulse_n_s": explosion_impulse,
        });
        if aid != 0 {
            if let Some(o) = exp_data.as_object_mut() {
                o.insert("free_assembly".to_string(), json!(true));
            }
        }
        world.emit(
            kinds::EXPLOSION,
            "ground",
            Some(eid),
            format!("tank uid {uid} exploded"),
            exp_data,
        );
        // Secondary damage to nearby parts on the same entity (same assembly only, as before).
        if let Some(e_now2) = world.state.get(eid).cloned() {
            let others: Vec<(u32, Vec3)> = if aid == 0 {
                e_now2
                    .assembly
                    .as_ref()
                    .map(|a| {
                        let root = assembly_root_pos(a);
                        a.parts
                            .iter()
                            .filter(|p| p.uid != uid && !p.destroyed && p.hp > 0.0)
                            .map(|p| (p.uid, crate::v4::legacy_to_v4(p.pos_local - root)))
                            .collect()
                    })
                    .unwrap_or_default()
            } else {
                e_now2
                    .free_assemblies
                    .iter()
                    .find(|f| f.id == aid)
                    .map(|f| {
                        f.parts
                            .iter()
                            .filter(|p| p.uid != uid && !p.destroyed && p.hp > 0.0)
                            .map(|p| (p.uid, p.local_position_craft_m))
                            .collect()
                    })
                    .unwrap_or_default()
            };
            for (ouid, local_v4) in others {
                let d = (local_v4 - part_local).norm();
                if d <= explosion_radius {
                    let falloff = (1.0 - d / explosion_radius).clamp(0.0, 1.0);
                    let other_max = find_part_view(&e_now2, aid, ouid).map(|v| v.max_hp).unwrap_or(100.0);
                    let secondary = 0.35 * other_max * falloff;
                    if secondary > 1e-6 {
                        *queue.entry((eid, aid, ouid)).or_insert(0.0) += secondary;
                    }
                }
            }
        }
        // Radial impulse + secondary damage on nearby other entities.
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        let mut impulses: Vec<(EntityId, Vec3, Vec3)> = Vec::new();
        let mut other_damage: Vec<((EntityId, u32, u32), f64)> = Vec::new();
        for oid in ids {
            if oid == eid {
                continue;
            }
            let Some(oe) = world.state.get(oid) else { continue };
            let (opb, _) = world
                .frames
                .transform_state(oe.frame, frame_body.id, oe.frame_pos(), Vec3::ZERO);
            let dir_vec = opb - part_world;
            let d = dir_vec.norm();
            if d > explosion_radius || !dir_vec.is_finite() {
                continue;
            }
            let falloff = (1.0 - d / explosion_radius).clamp(0.0, 1.0);
            let dir = if d > 1e-6 { dir_vec / d } else { opb.normalized() };
            let max_dv = 30.0_f64;
            let dv_frame = dir * (explosion_impulse * falloff / oe.body.mass.max(1.0)).min(max_dv);
            impulses.push((oid, opb, dv_frame));
            if let Some(oasm) = &oe.assembly {
                for op in &oasm.parts {
                    if op.destroyed || op.hp <= 0.0 {
                        continue;
                    }
                    let op_world = {
                        let pw = oe.frame_pos() + oe.body.attitude.rotate_vec(op.pos_local);
                        let (v, _) = world
                            .frames
                            .transform_state(oe.frame, frame_body.id, pw, Vec3::ZERO);
                        v
                    };
                    let d_part = (op_world - part_world).norm();
                    if d_part <= explosion_radius {
                        let f2 = (1.0 - d_part / explosion_radius).clamp(0.0, 1.0);
                        let secondary = 0.35 * op.max_hp * f2;
                        if secondary > 1e-6 {
                            other_damage.push(((oid, 0, op.uid), secondary));
                        }
                    }
                }
            }
        }
        for (oid, opb_for_frame, dv_frame) in impulses {
            let Some(oe) = world.state.get(oid) else { continue };
            let frame = oe.frame;
            let (_, dv_ent) = world
                .frames
                .transform_state(frame_body.id, frame, opb_for_frame, dv_frame);
            if let Some(oe_mut) = world.state.get_mut(oid) {
                let v = oe_mut.body.vel + dv_ent;
                if v.is_finite() {
                    oe_mut.body.vel = v;
                }
            }
        }
        for (key, v) in other_damage {
            *queue.entry(key).or_insert(0.0) += v;
        }
    }
    // ---- post-processing: refresh mass properties and run Plan-A breakup per touched assembly
    let touched_vec: Vec<(EntityId, u32)> = touched.into_iter().collect();
    for (eid, aid) in touched_vec {
        if aid == 0 {
            if let Some(e) = world.state.get_mut(eid) {
                e.refresh_assembly_mass_properties();
            }
            let destroyed: BTreeSet<u32> = match world.state.get(eid).and_then(|e| e.assembly.as_ref()) {
                Some(a) => a
                    .parts
                    .iter()
                    .filter(|p| p.destroyed || (p.hp <= 0.0 && p.max_hp > 0.0))
                    .map(|p| p.uid)
                    .collect(),
                None => BTreeSet::new(),
            };
            if !destroyed.is_empty() {
                split_primary_destroyed_parts(world, eid, cause);
            }
        } else {
            let destroyed: BTreeSet<u32> = match world
                .state
                .get(eid)
                .and_then(|e| e.free_assemblies.iter().find(|f| f.id == aid))
            {
                Some(f) => f
                    .parts
                    .iter()
                    .filter(|p| p.destroyed || (p.hp <= 0.0 && p.max_hp > 0.0))
                    .map(|p| p.uid)
                    .collect(),
                None => BTreeSet::new(),
            };
            if destroyed.is_empty() {
                continue;
            }
            let tick = world.tick;
            let Some(mut e) = world.state.remove(eid) else { continue };
            let Some(fi) = e.free_assemblies.iter().position(|f| f.id == aid) else {
                world.state.insert(e);
                continue;
            };
            let evs = split_free_assembly(&mut e, fi, &destroyed, cause, tick);
            world.state.insert(e);
            for (_aid, _from, _removed, _x, mut data) in evs {
                let separated = data
                    .as_object_mut()
                    .and_then(|o| o.remove("__separated"))
                    .and_then(|v| v.as_array().cloned())
                    .unwrap_or_default();
                if data["components"].as_array().map(|a| a.len() > 1).unwrap_or(false) {
                    let ev_id = world.emit(
                        kinds::STRUCTURAL_BREAKUP,
                        "structure",
                        Some(eid),
                        format!("assembly {aid} split into components"),
                        data,
                    );
                    for s in separated {
                        world.emit_child(
                            kinds::COMPONENT_SEPARATED,
                            "structure",
                            Some(eid),
                            format!(
                                "component {} separated with {} part(s)",
                                s["assembly_id"],
                                s["part_uids"].as_array().map(|a| a.len()).unwrap_or(0)
                            ),
                            json!({
                                "assembly_id": s["assembly_id"],
                                "from_assembly_id": aid,
                                "part_uids": s["part_uids"],
                                "removed_part_uid": s["part_uids"],
                                "cause": cause,
                                "mass_kg": s["mass_kg"],
                                "controlled": false,
                            }),
                            Some(ev_id),
                        );
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------------------------- capsule collision

/// Tapered capsule in legacy body axes (see module docs).
#[derive(Clone, Copy, Debug)]
struct Capsule {
    uid: u32,
    c: Vec3,
    half_h: f64,
    r_top: f64,
    r_bottom: f64,
}

impl Capsule {
    fn from_assembly_part(p: &AssemblyPart) -> Self {
        let r_top = if p.r_top_m > 1e-4 { p.r_top_m } else { 0.5 * p.size.x.max(0.1) };
        let r_bottom = if p.r_bottom_m > 1e-4 { p.r_bottom_m } else { 0.5 * p.size.x.max(0.1) };
        let h = if p.height_m > 1e-3 { p.height_m } else { p.size.z.max(0.1) };
        Capsule {
            uid: p.uid,
            c: p.pos_local,
            half_h: 0.5 * h,
            r_top: r_top.max(0.01),
            r_bottom: r_bottom.max(0.01),
        }
    }
    fn from_free_part(p: &FreePartRuntime) -> Self {
        let r_top = if p.r_top_m > 1e-4 { p.r_top_m } else { 0.5 };
        let r_bottom = if p.r_bottom_m > 1e-4 { p.r_bottom_m } else { 0.5 };
        let h = if p.height_m > 1e-3 { p.height_m } else { 0.5 };
        Capsule {
            uid: p.uid,
            c: crate::v4::v4_to_legacy(p.local_position_craft_m),
            half_h: 0.5 * h,
            r_top: r_top.max(0.01),
            r_bottom: r_bottom.max(0.01),
        }
    }
    /// Endpoints in legacy body axes: (top, r_top, bottom, r_bottom).
    fn endpoints_body(&self) -> (Vec3, f64, Vec3, f64) {
        let ht = (self.half_h - self.r_top).max(0.0);
        let hb = (self.half_h - self.r_bottom).max(0.0);
        (
            self.c - Vec3::Z * ht,
            self.r_top,
            self.c + Vec3::Z * hb,
            self.r_bottom,
        )
    }
    fn bounding_radius(&self) -> f64 {
        self.c.norm() + self.half_h.max(self.r_top.max(self.r_bottom)) + 0.05
    }
}

/// Closest points between two segments (Ericson, Real-Time Collision Detection 5.1.9).
fn closest_segments(p1: Vec3, q1: Vec3, p2: Vec3, q2: Vec3) -> (Vec3, Vec3) {
    let d1 = q1 - p1;
    let d2 = q2 - p2;
    let r = p1 - p2;
    let a = d1.dot(d1);
    let e = d2.dot(d2);
    let f = d2.dot(r);
    let (s, t);
    if a <= 1e-12 && e <= 1e-12 {
        return (p1, p2);
    }
    if a <= 1e-12 {
        s = 0.0;
        t = clamp(f / e, 0.0, 1.0);
    } else {
        let c = d1.dot(r);
        if e <= 1e-12 {
            t = 0.0;
            s = clamp(-c / a, 0.0, 1.0);
        } else {
            let b = d1.dot(d2);
            let denom = a * e - b * b;
            let mut s_ = if denom.abs() > 1e-12 {
                clamp((b * f - c * e) / denom, 0.0, 1.0)
            } else {
                0.0
            };
            let mut t_ = (b * s_ + f) / e;
            if t_ < 0.0 {
                t_ = 0.0;
                s_ = clamp(-c / a, 0.0, 1.0);
            } else if t_ > 1.0 {
                t_ = 1.0;
                s_ = clamp((b - c) / a, 0.0, 1.0);
            }
            s = s_;
            t = t_;
        }
    }
    (p1 + d1 * s, p2 + d2 * t)
}

#[derive(Clone, Copy, Debug)]
struct Contact {
    point: Vec3,
    /// Normal from B towards A.
    normal: Vec3,
    penetration: f64,
    a_uid: u32,
    b_uid: u32,
    r_a: Vec3,
    r_b: Vec3,
    vn0: f64,
    jn: f64,
    jt: f64,
}

fn capsule_pair_contact(
    a: &Capsule,
    pos_a: Vec3,
    att_a: Quat,
    b: &Capsule,
    pos_b: Vec3,
    att_b: Quat,
) -> Option<Contact> {
    let (a1b, ra1, a2b, ra2) = a.endpoints_body();
    let (b1b, rb1, b2b, rb2) = b.endpoints_body();
    let a1 = pos_a + att_a.rotate_vec(a1b);
    let a2 = pos_a + att_a.rotate_vec(a2b);
    let b1 = pos_b + att_b.rotate_vec(b1b);
    let b2 = pos_b + att_b.rotate_vec(b2b);
    let (ca, cb) = closest_segments(a1, a2, b1, b2);
    let ta = {
        let d = a2 - a1;
        let l2 = d.dot(d);
        if l2 > 1e-12 { clamp((ca - a1).dot(d) / l2, 0.0, 1.0) } else { 0.0 }
    };
    let tb = {
        let d = b2 - b1;
        let l2 = d.dot(d);
        if l2 > 1e-12 { clamp((cb - b1).dot(d) / l2, 0.0, 1.0) } else { 0.0 }
    };
    let ra = ra1 + (ra2 - ra1) * ta;
    let rb = rb1 + (rb2 - rb1) * tb;
    let delta = ca - cb;
    let d = delta.norm();
    let rsum = ra + rb;
    if d >= rsum {
        return None;
    }
    let normal = if d > 1e-9 {
        delta / d
    } else {
        let fallback = pos_a - pos_b;
        if fallback.norm() > 1e-9 { fallback.normalized() } else { Vec3::Y }
    };
    let point_a_surface = ca - normal * ra;
    let point_b_surface = cb + normal * rb;
    let point = (point_a_surface + point_b_surface) * 0.5;
    Some(Contact {
        point,
        normal,
        penetration: rsum - d,
        a_uid: a.uid,
        b_uid: b.uid,
        r_a: point - pos_a,
        r_b: point - pos_b,
        vn0: 0.0,
        jn: 0.0,
        jt: 0.0,
    })
}

// ------------------------------------------------------------------------------------- body kinematics

#[derive(Clone, Copy, Debug)]
struct Kin {
    pos: Vec3,
    vel: Vec3,
    att: Quat,
    ang_vel_body: Vec3,
    inv_mass: f64,
    inv_inertia_body: Mat3,
}

impl Kin {
    fn point_velocity(&self, r_world: Vec3) -> Vec3 {
        let w_world = self.att.rotate_vec(self.ang_vel_body);
        self.vel + w_world.cross(r_world)
    }
    fn apply_impulse(&mut self, r_world: Vec3, j_world: Vec3) {
        self.vel += j_world * self.inv_mass;
        let tau_w = r_world.cross(j_world);
        let tau_b = self.att.rotate_vec_inv(tau_w);
        self.ang_vel_body += self.inv_inertia_body.mul_vec(tau_b);
    }
    fn impulse_denom(&self, r_world: Vec3, dir_world: Vec3) -> f64 {
        let rn = r_world.cross(dir_world);
        let rn_b = self.att.rotate_vec_inv(rn);
        let ang_b = self.inv_inertia_body.mul_vec(rn_b);
        let ang_w = self.att.rotate_vec(ang_b);
        (self.inv_mass + dir_world.dot(ang_w.cross(r_world))).max(1e-12)
    }
}

// ------------------------------------------------------------------------------------- ground contact (free assemblies)

struct FreeGroundContact {
    r: Vec3,
    n: Vec3,
    pen: f64,
    part_uid: u32,
    point: Vec3,
}

fn free_ground_contacts(f: &FreeAssemblyRuntime, r_surf: f64, tol: f64) -> Vec<FreeGroundContact> {
    let mut out = Vec::new();
    for p in &f.parts {
        if p.destroyed || p.hp <= 0.0 {
            continue;
        }
        let cap = Capsule::from_free_part(p);
        let (a1b, ra1, a2b, ra2) = cap.endpoints_body();
        for (eb, r) in [(a1b, ra1), (a2b, ra2)] {
            let pw = f.position_frame_m + f.orientation_legacy.rotate_vec(eb);
            let mag = pw.norm();
            if mag < 1e-6 {
                continue;
            }
            let alt = mag - r_surf - r;
            if alt < tol {
                let n = pw / mag;
                let point = pw - n * r;
                out.push(FreeGroundContact {
                    r: point - f.position_frame_m,
                    n,
                    pen: (-alt).max(0.0),
                    part_uid: p.uid,
                    point,
                });
            }
        }
    }
    // Deterministic order: deepest first, ties by uid.
    out.sort_by(|a, b| {
        b.pen
            .partial_cmp(&a.pen)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| a.part_uid.cmp(&b.part_uid))
    });
    out.truncate(8);
    out
}

fn solve_two_body(ka: &mut Kin, kb: &mut Kin, contacts: &mut [Contact], restitution: f64, mu: f64, iterations: usize) {
    // initial relative normal speeds
    for c in contacts.iter_mut() {
        let va = ka.point_velocity(c.r_a);
        let vb = kb.point_velocity(c.r_b);
        c.vn0 = (va - vb).dot(c.normal);
        c.jn = 0.0;
        c.jt = 0.0;
    }
    for _ in 0..iterations.max(1) {
        for c in contacts.iter_mut() {
            let va = ka.point_velocity(c.r_a);
            let vb = kb.point_velocity(c.r_b);
            let vrel = va - vb;
            let vn = vrel.dot(c.normal);
            let denom = ka.impulse_denom(c.r_a, c.normal) + kb.impulse_denom(c.r_b, c.normal);
            let e = if c.vn0 < -0.5 { restitution } else { 0.0 };
            let dj = -(1.0 + e) * vn / denom;
            let new_jn = (c.jn + dj).max(0.0);
            let d = new_jn - c.jn;
            c.jn = new_jn;
            if d != 0.0 {
                let j = c.normal * d;
                ka.apply_impulse(c.r_a, j);
                kb.apply_impulse(c.r_b, -j);
            }
            // Coulomb friction
            let va = ka.point_velocity(c.r_a);
            let vb = kb.point_velocity(c.r_b);
            let vrel = va - vb;
            let vn2 = vrel.dot(c.normal);
            let vt = vrel - c.normal * vn2;
            let vt_mag = vt.norm();
            if vt_mag > 1e-9 && c.jn > 0.0 {
                let t = vt / vt_mag;
                let denom_t = ka.impulse_denom(c.r_a, t) + kb.impulse_denom(c.r_b, t);
                let djt = -vt_mag / denom_t;
                let max_f = mu * c.jn;
                let new_jt = clamp(c.jt + djt, -max_f, max_f);
                let d = new_jt - c.jt;
                c.jt = new_jt;
                if d != 0.0 {
                    let j = t * d;
                    ka.apply_impulse(c.r_a, j);
                    kb.apply_impulse(c.r_b, -j);
                }
            }
        }
    }
}

// ------------------------------------------------------------------------------------- sub-assembly step

/// v7: integrate every free / separated assembly as an independent 6-DOF rigid body
/// (gravity, per-assembly drag, spherical ground contact with sequential impulses) and apply
/// ground-impact damage through the unified damage entry.
pub fn step_free_assemblies(world: &mut World, cfg: Option<&GroundConfig>, dt: f64) {
    let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
    let tick = world.tick;
    let default_cfg = GroundConfig::default();
    let cfg = cfg.unwrap_or(&default_cfg);
    let params = DamageParams::from_ground(cfg);

    for id in ids {
        let has_free = world
            .state
            .get(id)
            .map(|e| !e.free_assemblies.is_empty())
            .unwrap_or(false);
        if !has_free {
            continue;
        }
        let Some(mut e) = world.state.remove(id) else { continue };
        let mut fi = 0usize;
        while fi < e.free_assemblies.len() {
            if !e.free_assemblies[fi].alive || e.free_assemblies[fi].mass_kg <= 0.0 {
                fi += 1;
                continue;
            }
            // --- central body & surface
            let Some(cid) = world.frames.central_body(e.free_assemblies[fi].frame) else {
                fi += 1;
                continue;
            };
            let Some(r_surf) = (if cfg.surface_radius > 0.0 {
                Some(cfg.surface_radius)
            } else {
                world.frames.get(cid).ok().map(|n| n.radius).filter(|r| *r > 0.0)
            }) else {
                fi += 1;
                continue;
            };
            let body_node: Option<crate::frames::FrameNode> = world.frames.get(cid).ok().cloned();
            // --- gravity + per-assembly aerodynamic drag
            {
                let f = &mut e.free_assemblies[fi];
                let frame = f.frame;
                let g = world.frames.gravity_two_body(frame, f.position_frame_m);
                let alt = (f.position_frame_m.norm() - r_surf).max(0.0);
                let rho = world.ambient.density_at_altitude(alt);
                let speed = f.velocity_frame_m_s.norm();
                let mut a_drag = Vec3::ZERO;
                if rho > 0.0 && speed > 1e-9 && f.mass_kg > 1e-9 {
                    let k = 0.5 * rho * f.drag_coefficient.max(0.0) * f.reference_area_m2.max(0.0) * speed / f.mass_kg;
                    a_drag = f.velocity_frame_m_s * (-k);
                    // A blunt body cannot decelerate faster than it reverses in one step.
                    let max_a = g.norm().max(1.0) * 12.0;
                    let am = a_drag.norm();
                    if am > max_a {
                        a_drag = a_drag * (max_a / am);
                    }
                }
                f.velocity_frame_m_s += (g + a_drag) * dt;
                f.position_frame_m += f.velocity_frame_m_s * dt;
                if f.ang_vel_body_rad_s.norm_sq() > 0.0 {
                    f.orientation_legacy = f.orientation_legacy.integrate_body(f.ang_vel_body_rad_s, dt);
                }
                f.orientation_legacy = f.orientation_legacy.normalize();
                f.attitude = crate::v4::attitude_legacy_to_v4(f.orientation_legacy);
            }
            // --- ground contact
            let (contacts, mut kin) = {
                let f = &e.free_assemblies[fi];
                let contacts = free_ground_contacts(f, r_surf, cfg.contact_tolerance_m.max(0.01));
                let inv_mass = 1.0 / f.mass_kg.max(1e-9);
                let inv_inertia = f
                    .inertia_body
                    .inverse()
                    .unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0)));
                let kin = Kin {
                    pos: f.position_frame_m,
                    vel: f.velocity_frame_m_s,
                    att: f.orientation_legacy,
                    ang_vel_body: f.ang_vel_body_rad_s,
                    inv_mass,
                    inv_inertia_body: inv_inertia,
                };
                (contacts, kin)
            };
            if !contacts.is_empty() {
                // initial approach speeds
                let mut approach = 0.0_f64;
                for c in &contacts {
                    let vn = kin.point_velocity(c.r).dot(c.n);
                    if -vn > approach {
                        approach = -vn;
                    }
                }
                // sequential impulse solve against the static planet (infinite mass)
                let static_kin = Kin {
                    pos: Vec3::ZERO,
                    vel: Vec3::ZERO,
                    att: Quat::IDENTITY,
                    ang_vel_body: Vec3::ZERO,
                    inv_mass: 0.0,
                    inv_inertia_body: Mat3::ZERO,
                };
                let mut contacts_c: Vec<Contact> = contacts
                    .iter()
                    .map(|c| Contact {
                        // static body B at origin; normal from B(planet) -> A is c.n
                        point: c.point,
                        normal: c.n,
                        penetration: c.pen,
                        a_uid: c.part_uid,
                        b_uid: 0,
                        r_a: c.r,
                        r_b: Vec3::ZERO,
                        vn0: 0.0,
                        jn: 0.0,
                        jt: 0.0,
                    })
                    .collect();
                let mut planet = static_kin;
                solve_two_body(&mut kin, &mut planet, &mut contacts_c, cfg.contact_restitution, cfg.dynamic_mu(), cfg.max_contact_iterations as usize);
                // position correction: push out along the deepest contact normal
                let deepest = contacts.iter().max_by(|a, b| {
                    a.pen
                        .partial_cmp(&b.pen)
                        .unwrap_or(std::cmp::Ordering::Equal)
                        .then_with(|| b.part_uid.cmp(&a.part_uid))
                });
                if let Some(dc) = deepest {
                    if dc.pen > cfg.contact_slop_m {
                        kin.pos += dc.n * ((dc.pen - cfg.contact_slop_m) * cfg.position_correction_fraction);
                    }
                }
                let total_jn: f64 = contacts_c.iter().map(|c| c.jn).sum();
                let deepest_uid = deepest.map(|c| c.part_uid).unwrap_or(0);
                let point = deepest.map(|c| c.point).unwrap_or(kin.pos);
                {
                    let f = &mut e.free_assemblies[fi];
                    f.position_frame_m = kin.pos;
                    f.velocity_frame_m_s = kin.vel;
                    f.ang_vel_body_rad_s = kin.ang_vel_body;
                    f.orientation_legacy = kin.att;
                    f.airborne_ticks = 0;
                    // resting detection
                    let quiet = kin.vel.norm() <= 0.06 && kin.ang_vel_body.norm() <= 0.12;
                    if quiet {
                        f.on_ground = true;
                        f.velocity_frame_m_s = Vec3::ZERO;
                        f.ang_vel_body_rad_s = Vec3::ZERO;
                        f.min_altitude_m = 0.0;
                    } else {
                        f.on_ground = false;
                        f.min_altitude_m = contacts.iter().map(|c| -(c.pen)).fold(f.min_altitude_m, f64::max).min(0.0).max(0.0);
                    }
                }
                let first_contact = !e.free_assemblies[fi].contact_reported;
                if first_contact {
                    e.free_assemblies[fi].contact_reported = true;
                    e.free_assemblies[fi].last_ground_event_tick = tick;
                    let aid = e.free_assemblies[fi].id;
                    let uids = e.free_assemblies[fi].part_uids.clone();
                    let pos = e.free_assemblies[fi].position_frame_m;
                    world.state.insert(e);
                    world.emit(
                        kinds::GROUND_CONTACT,
                        "ground",
                        Some(id),
                        format!("free assembly {aid} contacted ground at {:.2} m/s", approach),
                        json!({
                            "assembly_id": aid,
                            "part_uids": uids,
                            "free_assembly": true,
                            "impact_speed_m_s": approach,
                            "position_frame_m": pos.to_array(),
                            "min_altitude_m": 0.0,
                        }),
                    );
                    e = world.state.remove(id).unwrap();
                }
                // effective collision event + impact damage
                let aid_now = e.free_assemblies[fi].id;
                let since_coll = tick.saturating_sub(e.free_assemblies[fi].last_collision_event_tick);
                let do_damage = approach > cfg.damage_min_impact_speed_m_s;
                let mut dmg_total = 0.0;
                if do_damage {
                    let m = e.free_assemblies[fi].mass_kg.max(0.0);
                    let energy = 0.5 * m * approach * approach;
                    dmg_total = energy / cfg.damage_energy_per_hp_j.max(1e-9);
                }
                if first_contact
                    && (approach > 0.6)
                    && (since_coll >= 5 || e.free_assemblies[fi].last_collision_event_tick == 0)
                {
                    e.free_assemblies[fi].last_collision_event_tick = tick;
                    let uids = e.free_assemblies[fi].part_uids.clone();
                    world.state.insert(e);
                    world.emit(
                        kinds::ASSEMBLY_COLLISION,
                        "ground",
                        Some(id),
                        format!("assembly {aid_now} collided with ground at {:.2} m/s", approach),
                        json!({
                            "a_assembly_id": aid_now,
                            "b_assembly_id": Value::Null,
                            "b_kind": "ground",
                            "a_uid": deepest_uid,
                            "b_uid": Value::Null,
                            "relative_speed_mps": approach,
                            "impulse_n_s": total_jn,
                            "point_frame_m": point.to_array(),
                            "damage_hp": dmg_total,
                            "part_uids": uids,
                            "free_assembly": true,
                            "before_damage": true,
                        }),
                    );
                    e = world.state.remove(id).unwrap();
                }
                if do_damage && dmg_total > 0.0 {
                    // Distribute by max_hp share (same rule as before), then run unified damage.
                    let total_hp_max: f64 = e.free_assemblies[fi]
                        .parts
                        .iter()
                        .filter(|p| !p.destroyed && p.hp > 0.0)
                        .map(|p| p.max_hp.max(1.0))
                        .sum();
                    let mut q: BTreeMap<(EntityId, u32, u32), f64> = BTreeMap::new();
                    for p in &e.free_assemblies[fi].parts {
                        if p.destroyed || p.hp <= 0.0 {
                            continue;
                        }
                        let share = if total_hp_max > 0.0 {
                            dmg_total * (p.max_hp.max(1.0) / total_hp_max)
                        } else {
                            dmg_total
                        };
                        if share > 0.0 {
                            q.insert((id, aid_now, p.uid), share);
                        }
                    }
                    world.state.insert(e);
                    let mut chain = BTreeMap::new();
                    if let Some(bn) = body_node.as_ref() {
                        apply_damage_queue(world, &mut chain, bn, q, "ground_impact", &params);
                    }
                    e = world.state.remove(id).unwrap();
                }
                fi += 1;
                continue;
            } else {
                let f = &mut e.free_assemblies[fi];
                f.on_ground = false;
                f.airborne_ticks = f.airborne_ticks.saturating_add(1);
                if f.airborne_ticks >= 10 && f.contact_reported {
                    f.contact_reported = false;
                }
                let min_alt = free_min_altitude(f, r_surf);
                f.min_altitude_m = min_alt;
            }
            fi += 1;
        }
        world.state.insert(e);
    }
}

/// Lowest point altitude of a free assembly above the surface sphere (tapered capsule tips).
pub fn free_min_altitude(f: &FreeAssemblyRuntime, r_surf: f64) -> f64 {
    let mut min_alt = f64::INFINITY;
    for p in &f.parts {
        if p.destroyed || p.hp <= 0.0 {
            continue;
        }
        let cap = Capsule::from_free_part(p);
        let (a1b, ra1, a2b, ra2) = cap.endpoints_body();
        for (eb, r) in [(a1b, ra1), (a2b, ra2)] {
            let pw = f.position_frame_m + f.orientation_legacy.rotate_vec(eb);
            let d = pw.norm() - r_surf - r;
            if d < min_alt {
                min_alt = d;
            }
        }
    }
    if min_alt.is_finite() { min_alt } else { f.position_frame_m.norm() - r_surf }
}

// ------------------------------------------------------------------------------------- assembly vs assembly

struct AsmView {
    aid: u32,
    primary: bool,
    kin: Kin,
    bound: f64,
    parts: Vec<Capsule>,
}

fn asm_views(e: &Entity) -> Vec<AsmView> {
    let mut out = Vec::new();
    if let Some(asm) = &e.assembly {
        let parts: Vec<Capsule> = asm
            .parts
            .iter()
            .filter(|p| !p.destroyed && p.hp > 0.0)
            .map(Capsule::from_assembly_part)
            .collect();
        if !parts.is_empty() && e.body.mass > 0.0 {
            let bound = parts.iter().map(|c| c.bounding_radius()).fold(0.0_f64, f64::max);
            out.push(AsmView {
                aid: 0,
                primary: true,
                kin: Kin {
                    pos: e.frame_pos(),
                    vel: e.body.vel,
                    att: e.body.attitude,
                    ang_vel_body: e.body.ang_vel,
                    inv_mass: 1.0 / e.body.mass.max(1e-9),
                    inv_inertia_body: e.body.inv_inertia,
                },
                bound,
                parts,
            });
        }
    }
    for f in &e.free_assemblies {
        if !f.alive || f.mass_kg <= 0.0 {
            continue;
        }
        let parts: Vec<Capsule> = f
            .parts
            .iter()
            .filter(|p| !p.destroyed && p.hp > 0.0)
            .map(Capsule::from_free_part)
            .collect();
        if parts.is_empty() {
            continue;
        }
        let bound = parts.iter().map(|c| c.bounding_radius()).fold(0.0_f64, f64::max);
        out.push(AsmView {
            aid: f.id,
            primary: false,
            kin: Kin {
                pos: f.position_frame_m,
                vel: f.velocity_frame_m_s,
                att: f.orientation_legacy,
                ang_vel_body: f.ang_vel_body_rad_s,
                inv_mass: 1.0 / f.mass_kg.max(1e-9),
                inv_inertia_body: f.inertia_body.inverse().unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0))),
            },
            bound,
            parts,
        });
    }
    out
}

/// v7: geometric collision between different assemblies of each entity (primary vs free,
/// free vs free).  Same-assembly parts never collide.  Uses bounding-sphere broad phase and
/// exact tapered-capsule narrow phase with sequential impulses (restitution + Coulomb friction).
/// Emits one `AssemblyCollision` per contact pair per tick (debounced) and applies collision
/// damage once per debounce window through the unified damage entry.
pub fn resolve_assembly_collisions(
    world: &mut World,
    cfg: Option<&GroundConfig>,
    body_node: Option<&crate::frames::FrameNode>,
) {
    let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
    let tick = world.tick;
    let default_cfg = GroundConfig::default();
    let cfg = cfg.unwrap_or(&default_cfg);
    let params = DamageParams::from_ground(cfg);
    let resolved_body: Option<crate::frames::FrameNode> = body_node.cloned().or_else(|| {
        world
            .frames
            .find_by_name(&cfg.body)
            .and_then(|bid| world.frames.get(bid).ok().cloned())
    });

    for id in ids {
        let Some(e) = world.state.get(id) else { continue };
        let has_free_alive = e.free_assemblies.iter().any(|f| f.alive);
        if !has_free_alive || e.assembly.is_none() {
            continue;
        }
        let mut views = asm_views(e);
        if views.len() < 2 {
            continue;
        }
        let mut changed = false;
        let mut events: Vec<(Value, String)> = Vec::new();
        let mut damage_q: BTreeMap<(EntityId, u32, u32), f64> = BTreeMap::new();
        let mut update_debounce: Vec<(String, u64)> = Vec::new();
        let mut debounce = e.collision_debounce.clone();
        for i in 0..views.len() {
            for j in (i + 1)..views.len() {
                if views[i].aid == views[j].aid {
                    continue;
                }
                let d = (views[i].kin.pos - views[j].kin.pos).norm();
                if d > views[i].bound + views[j].bound {
                    continue;
                }
                let mut contacts: Vec<(Contact, usize, usize)> = Vec::new();
                for (pa, ca) in views[i].parts.iter().enumerate() {
                    for (pb, cb) in views[j].parts.iter().enumerate() {
                        if let Some(c) = capsule_pair_contact(
                            ca,
                            views[i].kin.pos,
                            views[i].kin.att,
                            cb,
                            views[j].kin.pos,
                            views[j].kin.att,
                        ) {
                            contacts.push((c, pa, pb));
                        }
                    }
                }
                if contacts.is_empty() {
                    continue;
                }
                contacts.sort_by(|x, y| {
                    y.0.penetration
                        .partial_cmp(&x.0.penetration)
                        .unwrap_or(std::cmp::Ordering::Equal)
                        .then_with(|| x.0.a_uid.cmp(&y.0.a_uid))
                        .then_with(|| x.0.b_uid.cmp(&y.0.b_uid))
                });
                contacts.truncate(4);
                let mut cs: Vec<Contact> = contacts.iter().map(|(c, _, _)| *c).collect();
                // split views so i and j can be borrowed mutably at once
                let (lo, hi) = if i < j { (i, j) } else { (j, i) };
                let mut a_kin = views[i].kin;
                let mut b_kin = views[j].kin;
                solve_two_body(&mut a_kin, &mut b_kin, &mut cs, 0.15, cfg.dynamic_mu().max(0.3), 8);
                // positional correction proportional to inverse mass
                let max_pen = contacts
                    .iter()
                    .map(|(c, _, _)| c.penetration)
                    .fold(0.0_f64, f64::max);
                let pen = (max_pen - cfg.contact_slop_m).max(0.0);
                if pen > 0.0 {
                    let n = contacts[0].0.normal;
                    let wa = a_kin.inv_mass;
                    let wb = b_kin.inv_mass;
                    let sum = (wa + wb).max(1e-12);
                    a_kin.pos += n * (pen * wa / sum * 0.8);
                    b_kin.pos -= n * (pen * wb / sum * 0.8);
                }
                let approach = cs.iter().map(|c| (-c.vn0).max(0.0)).fold(0.0_f64, f64::max);
                let total_jn: f64 = cs.iter().map(|c| c.jn).sum();
                let key = if views[lo].aid < views[hi].aid {
                    format!("{}-{}", views[lo].aid, views[hi].aid)
                } else {
                    format!("{}-{}", views[hi].aid, views[lo].aid)
                };
                let last_t = debounce.get(&key).copied();
                // "never reported" is NOT the same as "reported at tick 0"
                let can_report = match last_t {
                    None => true,
                    Some(t) => tick.saturating_sub(t) >= 5,
                };
                let mut dmg_total = 0.0;
                if can_report && approach > 1.0 && total_jn > 0.0 {
                    let energy = 0.5 * total_jn * approach;
                    dmg_total = energy / cfg.damage_energy_per_hp_j.max(1e-9);
                }
                if can_report && approach > 1.0 {
                    debounce.insert(key.clone(), tick);
                    update_debounce.push((key.clone(), tick));
                    let c0 = &cs[0];
                    events.push((
                        json!({
                            "a_assembly_id": views[i].aid,
                            "b_assembly_id": views[j].aid,
                            "b_kind": "assembly",
                            "a_uid": c0.a_uid,
                            "b_uid": c0.b_uid,
                            "relative_speed_mps": approach,
                            "impulse_n_s": total_jn,
                            "point_frame_m": c0.point.to_array(),
                            "damage_hp": dmg_total,
                            "a_primary": views[i].primary,
                            "b_primary": views[j].primary,
                        }),
                        format!(
                            "assembly {} collided with assembly {} at {:.2} m/s (J={:.1} N s)",
                            views[i].aid, views[j].aid, approach, total_jn
                        ),
                    ));
                    if dmg_total > 0.0 {
                        let ua = cs[0].a_uid;
                        let ub = cs[0].b_uid;
                        *damage_q.entry((id, views[i].aid, ua)).or_insert(0.0) += 0.5 * dmg_total;
                        *damage_q.entry((id, views[j].aid, ub)).or_insert(0.0) += 0.5 * dmg_total;
                    }
                }
                views[i].kin = a_kin;
                views[j].kin = b_kin;
                changed = true;
            }
        }
        if !changed {
            continue;
        }
        // write back kinematics
        if let Some(e_mut) = world.state.get_mut(id) {
            for key_tick in update_debounce {
                e_mut.collision_debounce.insert(key_tick.0, key_tick.1);
            }
            for v in &views {
                if v.primary {
                    e_mut.body.pos = v.kin.pos - e_mut.local_anchor;
                    e_mut.body.vel = v.kin.vel;
                    e_mut.body.ang_vel = v.kin.ang_vel_body;
                    e_mut.body.attitude = v.kin.att.normalize();
                } else if let Some(f) = e_mut.free_assemblies.iter_mut().find(|f| f.id == v.aid) {
                    f.position_frame_m = v.kin.pos;
                    f.velocity_frame_m_s = v.kin.vel;
                    f.ang_vel_body_rad_s = v.kin.ang_vel_body;
                    f.orientation_legacy = v.kin.att.normalize();
                    f.attitude = crate::v4::attitude_legacy_to_v4(f.orientation_legacy);
                }
            }
        }
        for (data, msg) in events {
            world.emit(kinds::ASSEMBLY_COLLISION, "collision", Some(id), msg, data);
        }
        if !damage_q.is_empty() {
            if let Some(bn) = &resolved_body {
                let mut chain = BTreeMap::new();
                apply_damage_queue(world, &mut chain, bn, damage_q, "assembly_collision", &params);
            }
        }
    }
}
