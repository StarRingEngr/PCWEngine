//! Ground domain: spherical surface contact on a reference body.
//!
//! Two collision models are supported:
//! - `legacy` (default): the v1/v2 single contact-radius sphere model. Existing scenarios omit
//!   `collision_model` and keep bit-for-bit legacy behaviour.
//! - `rigid_body` (v3): multi-point rigid-body contact over sampled part geometry with an
//!   anisotropic inertia tensor, sequential-impulse normal + Coulomb friction solve, restitution,
//!   penetration correction with slop, launch clamp (no fake contact events on the pad),
//!   hysteresis liftoff, stable-landing detection, crash tagging and parachute unloading.

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::frames::{FrameGraph, FrameId};
use crate::math::{clamp, Mat3, Quat, Vec3};
use crate::state::{Entity, EntityId};
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct GroundConfig {
    pub body: String,
    /// Surface radius (m); 0 means the body's mean radius.
    pub surface_radius: f64,
    pub restitution: f64,
    pub friction_mu: f64,
    pub landed_speed_threshold: f64,
    pub crash_speed: f64,
    pub step_ticks: Option<u32>,

    // ---- v3 rigid-body collision parameters (ignored when collision_model == "legacy") ----
    /// "legacy" (default) or "rigid_body".
    pub collision_model: String,
    /// Coefficient of restitution for genuine impacts (vn0 below restitution velocity threshold).
    pub contact_restitution: f64,
    /// Restitution is only applied when the initial normal approach speed exceeds this (m/s).
    pub restitution_velocity_threshold_m_s: f64,
    /// Contact generation tolerance (m): samples within this distance of the surface are contacts.
    pub contact_tolerance_m: f64,
    /// Penetration allowed without position correction (m).
    pub contact_slop_m: f64,
    /// Fraction of excess penetration removed per tick (Baumgarte-style split impulse position pass).
    pub position_correction_fraction: f64,
    /// Maximum sequential-impulse iterations per contact solve.
    pub max_contact_iterations: u32,
    /// New-contact normal approach speed above which a GroundImpact child event is emitted (m/s).
    pub impact_event_threshold_m_s: f64,
    /// Normal impact speed that sets crashed=true (m/s).
    pub rigid_crash_speed_m_s: f64,
    /// Consecutive supported + slow ticks required before Landed is emitted.
    pub stable_landed_ticks: u32,
    /// COM linear speed threshold for stable support (m/s).
    pub stable_linear_speed_m_s: f64,
    /// Minimum simultaneously touching sampled points required for a stable support polygon.
    pub stable_min_contacts: usize,
    /// Body angular speed threshold for stable support (rad/s).
    pub stable_angular_speed_rad_s: f64,
    /// Consecutive no-contact ticks required before Liftoff is declared / contact episode resets.
    pub contact_release_ticks: u32,
    /// Optional static friction coefficient (defaults to friction_mu).
    pub static_friction_mu: Option<f64>,
    /// Optional dynamic friction coefficient (defaults to 0.8 * friction_mu).
    pub dynamic_friction_mu: Option<f64>,
    /// Tangential slip speed below which static friction is used (m/s).
    pub static_friction_speed_m_s: f64,
    /// Initial capture distance to the pad for launch clamping (m).
    pub clamp_capture_m: f64,
    /// Thrust-to-weight ratio above which the launch clamp releases.
    pub clamp_release_twr: f64,
    /// Time window over which contact impulse is spread when reporting structural load (s).
    pub structural_load_duration_s: f64,
    /// v4 impact damage: energy (J) per point of part HP lost.
    pub damage_energy_per_hp_j: f64,
    /// v4 minimum normal approach speed (m/s) for contact damage. Static resting
    /// contacts (weight carried over one tick) stay far below this threshold.
    #[serde(default = "default_damage_min_impact_speed")]
    pub damage_min_impact_speed_m_s: f64,
    /// v4 tank explosion energy released per kg of remaining propellant (J/kg).
    pub explosion_energy_per_kg_j: f64,
    /// Maximum chained explosions per entity in a short window (v4).
    pub explosion_max_chain: u32,
    /// Minimum ticks between chained explosions on one entity (v4).
    pub explosion_chain_interval_ticks: u64,
}

fn default_damage_min_impact_speed() -> f64 {
    1.0
}

impl Default for GroundConfig {
    fn default() -> Self {
        Self {
            body: "Earth".to_string(),
            surface_radius: 0.0,
            restitution: 0.0,
            friction_mu: 0.5,
            landed_speed_threshold: 5.0,
            crash_speed: 100.0,
            step_ticks: None,
            collision_model: "legacy".to_string(),
            contact_restitution: 0.05,
            restitution_velocity_threshold_m_s: 0.5,
            contact_tolerance_m: 0.01,
            contact_slop_m: 0.002,
            position_correction_fraction: 1.0,
            max_contact_iterations: 16,
            impact_event_threshold_m_s: 0.6,
            rigid_crash_speed_m_s: 12.0,
            stable_landed_ticks: 20,
            stable_linear_speed_m_s: 1.0,
            stable_min_contacts: 3,
            stable_angular_speed_rad_s: 0.35,
            contact_release_ticks: 3,
            static_friction_mu: None,
            dynamic_friction_mu: None,
            static_friction_speed_m_s: 0.05,
            clamp_capture_m: 0.01,
            clamp_release_twr: 1.02,
            structural_load_duration_s: 0.03,
            damage_energy_per_hp_j: 180.0,
            damage_min_impact_speed_m_s: 1.0,
            // Effective chemical-to-blast energy released per kg of trapped propellant (J/kg).
            // 20 MJ/kg is a conservative kerolox combustion/blast coupling coefficient for
            // gameplay-scale structural explosions (see docs/04_DomainModels.md v4).
            explosion_energy_per_kg_j: 20_000_000.0,
            explosion_max_chain: 4,
            explosion_chain_interval_ticks: 2,
        }
    }
}

impl GroundConfig {
    pub fn static_mu(&self) -> f64 {
        self.static_friction_mu.unwrap_or(self.friction_mu).max(0.0)
    }
    pub fn dynamic_mu(&self) -> f64 {
        self.dynamic_friction_mu.unwrap_or(self.friction_mu * 0.8).max(0.0)
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct RigidEntityState {
    initialized: bool,
    clamped: bool,
    clamp_pos: Option<[f64; 3]>,
    clamp_att: Option<[f64; 4]>,
    in_contact: bool,
    had_support_phase: bool,
    separated_ticks: u32,
    support_ticks: u32,
    landed_reported: bool,
    crashed: bool,
    #[serde(default)]
    explosion_count: u32,
    #[serde(default)]
    last_explosion_tick: u64,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct GroundState {
    // Legacy state (kept identical for old saves/scenarios).
    in_contact: BTreeMap<EntityId, bool>,
    landed_reported: BTreeMap<EntityId, bool>,
    last_impact_speed: BTreeMap<EntityId, f64>,
    #[serde(default)]
    rigid: BTreeMap<EntityId, RigidEntityState>,
    #[serde(default)]
    explosion_chain: BTreeMap<EntityId, (u32, u64)>,
}

pub struct GroundModel {
    cfg: GroundConfig,
    body: FrameId,
    interval: u32,
    state: GroundState,
}

impl GroundModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64, frames: &FrameGraph) -> Result<Self, String> {
        let cfg: GroundConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("ground config: {e}"))?;
        if !(0.0..=1.0).contains(&cfg.restitution) || cfg.friction_mu < 0.0 {
            return Err("ground: restitution must be 0..1 and friction_mu >= 0".to_string());
        }
        if cfg.collision_model != "legacy" && cfg.collision_model != "rigid_body" {
            return Err(format!(
                "ground: collision_model must be 'legacy' or 'rigid_body', got '{}'",
                cfg.collision_model
            ));
        }
        if !(0.0..=1.0).contains(&cfg.contact_restitution) {
            return Err("ground: contact_restitution must be 0..1".to_string());
        }
        if cfg.contact_tolerance_m < 0.0
            || cfg.contact_slop_m < 0.0
            || !(0.0..=1.0).contains(&cfg.position_correction_fraction)
            || cfg.max_contact_iterations == 0
            || cfg.rigid_crash_speed_m_s <= 0.0
            || cfg.stable_landed_ticks == 0
            || cfg.stable_min_contacts == 0
            || cfg.contact_release_ticks == 0
            || cfg.structural_load_duration_s <= 0.0
            || cfg.clamp_release_twr <= 0.0
            || cfg.damage_energy_per_hp_j <= 0.0
            || cfg.damage_min_impact_speed_m_s < 0.0
            || cfg.explosion_energy_per_kg_j <= 0.0
            || cfg.explosion_max_chain == 0
        {
            return Err("ground: invalid rigid-body collision parameters".to_string());
        }
        let body = frames
            .find_by_name(&cfg.body)
            .ok_or_else(|| format!("ground: body frame '{}' not found", cfg.body))?;
        let interval = compute_interval(0.01, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            body,
            interval,
            state: GroundState::default(),
        })
    }

    pub fn is_rigid_body(&self) -> bool {
        self.cfg.collision_model == "rigid_body"
    }
}

#[derive(Clone, Debug)]
struct ContactPoint {
    r_b: Vec3,
    n_b: Vec3,
    t1_b: Vec3,
    t2_b: Vec3,
    pen: f64,
    vn0: f64,
    target_vn: f64,
    jn: f64,
    jt1: f64,
    jt2: f64,
    part_uid: Option<u32>,
    part_def: String,
    position_local_v4: Vec3,
}

fn set_tag_bool(e: &mut Entity, key: &str, v: bool) {
    e.tags.insert(key.to_string(), if v { "true" } else { "false" }.to_string());
}

/// Sampled collision geometry for one part: cylinder-like rings at both ends and the middle
/// plus end-cap centers, in part-local coordinates (origin = part center, +Z aft/down).
fn part_sample_points(size: Vec3) -> Vec<Vec3> {
    if !(size.x > 0.0 && size.y > 0.0 && size.z > 0.0) {
        return vec![Vec3::ZERO];
    }
    let rx = size.x * 0.5;
    let ry = size.y * 0.5;
    let hz = size.z * 0.5;
    let mut out = Vec::new();
    for z in [-hz, 0.0, hz] {
        out.push(Vec3::new(0.0, 0.0, z));
        for k in 0..8 {
            let a = k as f64 * std::f64::consts::TAU / 8.0;
            out.push(Vec3::new(rx * a.cos(), ry * a.sin(), z));
        }
    }
    out
}

/// Collision sample positions relative to the entity COM in body axes. Assemblies use every
/// part's real box/cylinder size and COM-relative position; point entities use their center.
/// Returns parallel point and metadata arrays (part uid/def and craft-local position).
fn collision_points_body(e: &Entity) -> (Vec<Vec3>, Vec<(Option<u32>, String, Vec3)>) {
    if let Some(asm) = &e.assembly {
        let root_pos = asm
            .parts
            .iter()
            .find(|p| p.parent_uid.is_none() || p.kind == "controller")
            .or_else(|| asm.parts.first())
            .map(|p| p.pos_local)
            .unwrap_or(Vec3::ZERO);
        let mut pts = Vec::new();
        let mut meta = Vec::new();
        for p in &asm.parts {
            if p.destroyed { continue; }
            for s in part_sample_points(p.size) {
                pts.push(p.pos_local + s);
                let local_legacy = p.pos_local + s - root_pos;
                meta.push((Some(p.uid), p.def.clone(), crate::v4::legacy_to_v4(local_legacy)));
            }
        }
        if !pts.is_empty() {
            return (pts, meta);
        }
    }
    (vec![Vec3::ZERO], vec![(None, String::new(), Vec3::ZERO)])
}

pub(crate) fn assembly_root_pos(asm: &crate::builder::Assembly) -> Vec3 {
    asm.parts
        .iter()
        .find(|p| p.parent_uid.is_none() || p.kind == "controller")
        .or_else(|| asm.parts.first())
        .map(|p| p.pos_local)
        .unwrap_or(Vec3::ZERO)
}

fn tangent_basis(n: Vec3) -> (Vec3, Vec3) {
    let helper = if n.x.abs() < 0.8 { Vec3::X } else { Vec3::Y };
    let t1 = helper.reject_from(n).normalized();
    let t2 = n.cross(t1).normalized();
    (t1, t2)
}

fn effective_mass(inv_m: f64, inv_i: &Mat3, r: Vec3, d: Vec3) -> f64 {
    let angular = inv_i.mul_vec(r.cross(d)).cross(r);
    (inv_m + d.dot(angular)).max(1e-12)
}

fn finite_vec(v: Vec3) -> bool {
    v.is_finite()
}

/// Signed minimum clearance over all sampled collision points for a candidate pose.
fn min_point_clearance(points: &[Vec3], att: Quat, pb: Vec3, r_surf: f64) -> f64 {
    let mut min_c = f64::INFINITY;
    for r_b in points {
        let pw = pb + att.rotate_vec(*r_b);
        let c = pw.norm() - r_surf;
        if c < min_c {
            min_c = c;
        }
    }
    if min_c.is_finite() { min_c } else { 0.0 }
}

impl DomainModel for GroundModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "ground".to_string(),
            name: if self.is_rigid_body() {
                "Ground (multi-point rigid-body contact)".to_string()
            } else {
                "Ground (sphere terrain contact)".to_string()
            },
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.01,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#2".to_string()],
            author: "PCWEngine AI".to_string(),
            description: if self.is_rigid_body() {
                "Sampled multi-point rigid-body contact, sequential impulses + Coulomb friction, launch clamp, stable landing, crash/breakup load hand-off."
                    .to_string()
            } else {
                "Spherical surface contact, inelastic impact + friction, rover traction.".to_string()
            },
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        let body = match world.frames.get(self.body) {
            Ok(b) => b.clone(),
            Err(_) => return,
        };
        let r_surf = if self.cfg.surface_radius > 0.0 {
            self.cfg.surface_radius
        } else {
            body.radius
        };
        if r_surf <= 0.0 {
            return;
        }
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            if self.is_rigid_body() {
                self.step_rigid_entity(world, dt, &body, r_surf, id);
            } else {
                self.step_legacy_entity(world, dt, &body, r_surf, id);
            }
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state = serde_json::from_value(v.clone()).map_err(|e| format!("ground state: {e}"))?;
        Ok(())
    }
}

impl GroundModel {
    /// Original v1/v2 single-radius contact path. Kept unchanged for old scenarios/replays.
    fn step_legacy_entity(
        &mut self,
        world: &mut World,
        dt: f64,
        body: &crate::frames::FrameNode,
        r_surf: f64,
        id: EntityId,
    ) {
        let Some(e) = world.state.get(id) else {
            return;
        };
        let frame = e.frame;
        let p = e.frame_pos();
        let v = e.body.vel;
        let contact_radius = e.tag_f64("contact_radius", 0.0).max(0.0);
        let drive_accel = e.tag_f64("drive_accel", 0.0);
        let throttle = clamp(e.control.throttle, 0.0, 1.0);
        let attitude = e.body.attitude;
        let was_contact = *self.state.in_contact.get(&id).unwrap_or(&false);

        let (pb, vb) = world.frames.transform_state(frame, self.body, p, v);
        let r = pb.norm();
        let limit = r_surf + contact_radius;
        if r > limit || r <= 1e-6 {
            if was_contact {
                self.state.in_contact.insert(id, false);
                self.state.landed_reported.insert(id, false);
                if let Some(e) = world.state.get_mut(id) {
                    e.landed = false;
                }
                world.emit(
                    kinds::LIFTOFF,
                    "ground",
                    Some(id),
                    "left the surface",
                    json!({"altitude_m": r - r_surf}),
                );
            }
            return;
        }
        let up = pb / r;
        let p_new = up * limit;
        let v_rad = vb.dot(up);
        let v_t = vb - up * v_rad;
        let mut v_rad_new = v_rad;
        let mut v_t_new = v_t;
        let driven = throttle > 0.0 && drive_accel > 0.0;
        let mut impact_data: Option<Value> = None;
        if !was_contact {
            // First touch: impact impulse.
            let impact_speed = vb.norm();
            let radial_speed = (-v_rad).max(0.0);
            let lat_deg = (p_new.z / p_new.norm()).clamp(-1.0, 1.0).asin().to_degrees();
            let lon_deg = p_new.y.atan2(p_new.x).to_degrees();
            impact_data = Some(json!({
                "impact_speed_m_s": impact_speed,
                "radial_impact_speed_m_s": radial_speed,
                "position_body_frame_m": p_new.to_array(),
                "latitude_deg": lat_deg,
                "longitude_deg": lon_deg,
                "body": body.name,
                "crashed": impact_speed > e.tag_f64("crash_speed", self.cfg.crash_speed),
            }));
            self.state.last_impact_speed.insert(id, impact_speed);
            self.state.in_contact.insert(id, true);
            self.state.landed_reported.insert(id, false);
        }
        if v_rad_new < 0.0 {
            // Normal impulse: v_rad' = -e * v_rad (inelastic for e = 0).
            let jn = -(1.0 + self.cfg.restitution) * v_rad_new;
            v_rad_new = -self.cfg.restitution * v_rad_new;
            let vt_mag = v_t_new.norm();
            // Driven rovers supply their own traction; resting gravity impulses must not
            // cancel wheel thrust through Coulomb friction every tick.
            if vt_mag > 1e-12 && self.cfg.friction_mu > 0.0 && !driven {
                let reduction = (self.cfg.friction_mu * jn / vt_mag).min(1.0);
                v_t_new = v_t_new * (1.0 - reduction);
            }
        }
        // Sustained contact: rover traction or Coulomb friction.
        if driven {
            let fwd = attitude.rotate_vec(Vec3::X);
            let fwd_t = fwd.reject_from(up);
            if fwd_t.norm_sq() > 1e-12 {
                v_t_new += fwd_t.normalized() * (throttle * drive_accel * dt);
            }
        } else if v_rad_new.abs() < 1e-6 {
            let g_local = if body.mu > 0.0 && r > 1.0 {
                body.mu / (r * r)
            } else {
                0.0
            };
            let dv = self.cfg.friction_mu * g_local * dt;
            let vt_mag = v_t_new.norm();
            if vt_mag > 0.0 {
                let f = ((vt_mag - dv).max(0.0) / vt_mag).max(0.0);
                v_t_new = v_t_new * f;
            }
        }
        let vb_new = v_t_new + up * v_rad_new.max(0.0);
        let (p_ent_new, v_ent_new) = world.frames.transform_state(self.body, frame, p_new, vb_new);
        let dv = v_ent_new - v;
        {
            let e = world.state.get_mut(id).unwrap();
            e.set_frame_pos(p_ent_new);
            e.body.vel = v_ent_new;
        }
        if dv.norm_sq() > 0.0 {
            world.add_load_accel(id, dv / dt.max(1e-9));
        }
        if let Some(data) = impact_data {
            let contact_ev = world.emit(
                kinds::GROUND_CONTACT,
                "ground",
                Some(id),
                "surface contact",
                data.clone(),
            );
            world.emit_child(
                kinds::GROUND_IMPACT,
                "ground",
                Some(id),
                "surface impact",
                data,
                Some(contact_ev),
            );
        }
        let post_speed = vb_new.norm();
        let reported = *self.state.landed_reported.get(&id).unwrap_or(&false);
        if !reported && post_speed <= self.cfg.landed_speed_threshold && v_rad_new <= 1e-6 {
            self.state.landed_reported.insert(id, true);
            if let Some(e) = world.state.get_mut(id) {
                e.landed = true;
            }
            world.emit(
                kinds::LANDED,
                "ground",
                Some(id),
                "landed",
                json!({"speed_m_s": post_speed, "body": body.name}),
            );
        }
    }

    /// v3 multi-point rigid-body contact step for one entity.
    fn step_rigid_entity(
        &mut self,
        world: &mut World,
        dt: f64,
        body: &crate::frames::FrameNode,
        r_surf: f64,
        id: EntityId,
    ) {
        let Some(e0) = world.state.get(id).cloned() else {
            return;
        };
        let frame = e0.frame;
        let p_frame = e0.frame_pos();
        let v_frame = e0.body.vel;
        let (pb, vb) = world.frames.transform_state(frame, self.body, p_frame, v_frame);
        if !finite_vec(pb) || !finite_vec(vb) || !pb.is_finite() || !e0.body.mass.is_finite() {
            return;
        }
        // Fully destroyed assemblies (or any zero/invalid-mass body) are inert debris:
        // never feed them into the contact impulse solver (which would otherwise divide by a
        // tiny clamped mass and produce unphysical velocities).
        if e0.body.mass <= 1e-6
            || e0.tags.get("inert_debris").map(|s| s == "true").unwrap_or(false)
        {
            if let Some(e) = world.state.get_mut(id) {
                e.body.vel = Vec3::ZERO;
                e.body.ang_vel = Vec3::ZERO;
            }
            world.diag.ground_contact_count.insert(id, 0);
            return;
        }
        let r_center = pb.norm();
        if r_center <= 1e-6 {
            return;
        }
        let att: Quat = e0.body.attitude.normalize();
        let wb0 = e0.body.ang_vel;
        let mass = e0.body.mass.max(1e-6);
        let inv_m = 1.0 / mass;
        let inv_i = if e0.body.inertia.is_finite() && e0.body.inertia.det().abs() > 1e-18 {
            e0.body
                .inertia
                .inverse()
                .unwrap_or_else(|| Mat3::from_diag(Vec3::splat(1.0 / (mass * 0.01 + 1e-9))))
        } else {
            Mat3::from_diag(Vec3::splat(1.0 / (mass * 0.01 + 1e-9)))
        };
        let (points, point_meta) = collision_points_body(&e0);
        let up_center = pb.normalized();

        // ---- Initialization / launch clamp --------------------------------------------------
        let mut rigid = self.state.rigid.get(&id).cloned().unwrap_or_default();
        if !rigid.initialized {
            rigid.initialized = true;
            let mut min_clearance = f64::INFINITY;
            for r_b in &points {
                let pw = pb + att.rotate_vec(*r_b);
                let dist = pw.norm();
                if dist > 1e-9 {
                    min_clearance = min_clearance.min(dist - r_surf);
                }
            }
            let low_speed = vb.norm() <= 0.5 && wb0.norm() <= 0.2;
            let capture = self.cfg.clamp_capture_m;
            if world.tick <= 1
                && low_speed
                && min_clearance <= capture
                && min_clearance >= -capture * 10.0
            {
                // Snap the deepest point exactly onto the surface along the local radial.
                let snap = up_center * (-min_clearance);
                let pb_snap = pb + snap;
                let (p_ent_snap, _) =
                    world.frames.transform_state(self.body, frame, pb_snap, Vec3::ZERO);
                rigid.clamped = true;
                rigid.clamp_pos = Some(pb_snap.to_array());
                rigid.clamp_att = Some([att.w, att.x, att.y, att.z]);
                rigid.in_contact = true;
                rigid.had_support_phase = true;
                rigid.separated_ticks = 0;
                rigid.support_ticks = 0;
                rigid.landed_reported = false;
                if let Some(e) = world.state.get_mut(id) {
                    e.set_frame_pos(p_ent_snap);
                    e.body.vel = Vec3::ZERO;
                    e.body.ang_vel = Vec3::ZERO;
                    e.body.attitude = att;
                    e.landed = false;
                    set_tag_bool(e, "launch_clamp", true);
                    set_tag_bool(e, "in_ground_contact", true);
                }
                world.diag.ground_contact_count.insert(id, points.len());
                world.diag.ground_clamped.insert(id, true);
                world.diag.ground_clearance_m.insert(id, 0.0);
                self.state.rigid.insert(id, rigid);
                return;
            }
            rigid.clamped = false;
        }

        if rigid.clamped {
            // Held by the launch clamp until axial thrust exceeds weight * release TWR.
            let clamp_pos = rigid
                .clamp_pos
                .map(Vec3::from_array)
                .unwrap_or(pb);
            let clamp_att = rigid
                .clamp_att
                .map(|q| Quat { w: q[0], x: q[1], y: q[2], z: q[3] }.normalize())
                .unwrap_or(att);
            let r_now = clamp_pos.norm().max(1e-6);
            let g_local = if body.mu > 0.0 {
                body.mu / (r_now * r_now)
            } else {
                9.80665
            };
            let weight = mass * g_local;
            let thrust = world.diag.thrust_n.get(&id).copied().unwrap_or(0.0);
            let release = thrust > weight * self.cfg.clamp_release_twr;
            if !release {
                let (p_ent, _) =
                    world.frames.transform_state(self.body, frame, clamp_pos, Vec3::ZERO);
                if let Some(e) = world.state.get_mut(id) {
                    e.set_frame_pos(p_ent);
                    e.body.vel = Vec3::ZERO;
                    e.body.ang_vel = Vec3::ZERO;
                    e.body.attitude = clamp_att;
                    e.landed = false;
                    set_tag_bool(e, "launch_clamp", true);
                    set_tag_bool(e, "in_ground_contact", true);
                }
                world.diag.ground_contact_count.insert(id, points.len());
                world.diag.ground_clamped.insert(id, true);
                world.diag.ground_clearance_m.insert(id, 0.0);
                self.state.rigid.insert(id, rigid);
                return;
            }
            // Released: continue into the free rigid-body solver this same tick.
            rigid.clamped = false;
            rigid.clamp_pos = None;
            rigid.clamp_att = None;
            if let Some(e) = world.state.get_mut(id) {
                set_tag_bool(e, "launch_clamp", false);
                set_tag_bool(e, "in_ground_contact", false);
            }
        }

        // ---- Contact detection -------------------------------------------------------------
        let mut contacts: Vec<ContactPoint> = Vec::new();
        let v_b_world0 = vb;
        let v_body0 = att.rotate_vec_inv(v_b_world0);
        let w_body = wb0;
        for (point_idx, r_b) in points.iter().enumerate() {
            let pw = pb + att.rotate_vec(*r_b);
            let dist = pw.norm();
            if dist <= 1e-9 {
                continue;
            }
            let pen = r_surf - dist;
            if pen < -self.cfg.contact_tolerance_m {
                continue;
            }
            let n_world = pw / dist;
            let n_b = att.rotate_vec_inv(n_world).normalized();
            if !n_b.is_finite() {
                continue;
            }
            let v_point_b = v_body0 + w_body.cross(*r_b);
            let vn0 = v_point_b.dot(n_b);
            let (t1_b, t2_b) = tangent_basis(n_b);
            let target_vn = if vn0 < -self.cfg.restitution_velocity_threshold_m_s {
                -self.cfg.contact_restitution * vn0
            } else {
                0.0
            };
            let (part_uid, part_def, position_local_v4) = point_meta
                .get(point_idx)
                .cloned()
                .unwrap_or((None, String::new(), Vec3::ZERO));
            contacts.push(ContactPoint {
                r_b: *r_b,
                n_b,
                t1_b,
                t2_b,
                pen: pen.max(0.0),
                vn0,
                target_vn,
                jn: 0.0,
                jt1: 0.0,
                jt2: 0.0,
                part_uid,
                part_def,
                position_local_v4,
            });
        }

        let has_contact = !contacts.is_empty();

        // ---- Contact episode / liftoff hysteresis ------------------------------------------
        if has_contact {
            if !rigid.had_support_phase {
                // New contact episode (not initial clamp, not a tiny bounce gap).
                let impact_speed = vb.norm();
                let normal_impact_speed = contacts
                    .iter()
                    .map(|c| (-c.vn0).max(0.0))
                    .fold(0.0_f64, f64::max);
                let crash_threshold = e0.tag_f64("crash_speed", self.cfg.rigid_crash_speed_m_s);
                let crashed = normal_impact_speed >= crash_threshold || rigid.crashed;
                if crashed {
                    rigid.crashed = true;
                }
                rigid.had_support_phase = true;
                rigid.in_contact = true;
                rigid.separated_ticks = 0;
                rigid.support_ticks = 0;
                rigid.landed_reported = false;

                // Solve is run below; event data is finalized after impulses have been computed.
                let solved = self.solve_and_apply(
                    world,
                    dt,
                    body,
                    r_surf,
                    id,
                    frame,
                    &e0,
                    att,
                    pb,
                    vb,
                    w_body,
                    inv_m,
                    &inv_i,
                    &mut contacts,
                );
                let (vb_new, wb_new, pb_new) = (solved.3, solved.4, solved.2);
                self.apply_contact_damage(world, dt, body, id, &contacts);

                let (points_json, max_jn, total_jn) = contacts_json(&contacts);
                let contact_data = json!({
                    "body": body.name,
                    "impact_speed_m_s": impact_speed,
                    "normal_impact_speed_m_s": normal_impact_speed,
                    "contact_count": contacts.len(),
                    "max_normal_impulse_n_s": max_jn,
                    "total_normal_impulse_n_s": total_jn,
                    "crashed": crashed,
                    "speed_m_s": vb.norm(),
                    "normal_impact_speed": normal_impact_speed,
                    "radial_impact_speed_m_s": normal_impact_speed,
                    "points": points_json,
                });
                if crashed {
                    if let Some(e) = world.state.get_mut(id) {
                        set_tag_bool(e, "crashed", true);
                    }
                }
                let contact_ev = world.emit(
                    kinds::GROUND_CONTACT,
                    "ground",
                    Some(id),
                    if crashed { "surface impact (crash)" } else { "surface contact" },
                    contact_data.clone(),
                );
                if normal_impact_speed >= self.cfg.impact_event_threshold_m_s || crashed {
                    world.emit_child(
                        kinds::GROUND_IMPACT,
                        "ground",
                        Some(id),
                        if crashed { "surface impact (crash)" } else { "surface impact" },
                        contact_data,
                        Some(contact_ev),
                    );
                }
                self.finish_support(
                    world,
                    body,
                    r_surf,
                    id,
                    att,
                    pb_new,
                    vb_new,
                    wb_new,
                    &points,
                    contacts.len(),
                    &mut rigid,
                );
                if let Some(e) = world.state.get_mut(id) {
                    set_tag_bool(e, "in_ground_contact", true);
                }
                world.diag.ground_contact_count.insert(id, contacts.len());
                world.diag.ground_clamped.insert(id, false);
                world.diag.ground_clearance_m.insert(
                    id,
                    min_point_clearance(&points, att, pb_new, r_surf),
                );
                self.state.rigid.insert(id, rigid);
                return;
            }
            // Continued contact (or bounce within hysteresis).
            rigid.in_contact = true;
            rigid.separated_ticks = 0;
            let solved = self.solve_and_apply(
                world,
                dt,
                body,
                r_surf,
                id,
                frame,
                &e0,
                att,
                pb,
                vb,
                w_body,
                inv_m,
                &inv_i,
                &mut contacts,
            );
            let (vb_new, wb_new, pb_new) = (solved.3, solved.4, solved.2);
            self.apply_contact_damage(world, dt, body, id, &contacts);
            self.finish_support(
                world,
                body,
                r_surf,
                id,
                att,
                pb_new,
                vb_new,
                wb_new,
                &points,
                contacts.len(),
                &mut rigid,
            );
            if let Some(e) = world.state.get_mut(id) {
                set_tag_bool(e, "in_ground_contact", true);
            }
            world.diag.ground_contact_count.insert(id, contacts.len());
            world.diag.ground_clamped.insert(id, false);
            world.diag.ground_clearance_m.insert(
                id,
                min_point_clearance(&points, att, pb_new, r_surf),
            );
            self.state.rigid.insert(id, rigid);
            return;
        }

        // ---- No contacts: airborne bookkeeping & Liftoff hysteresis ------------------------
        rigid.in_contact = false;
        if let Some(e) = world.state.get_mut(id) {
            set_tag_bool(e, "in_ground_contact", false);
        }
        world.diag.ground_contact_count.insert(id, 0);
        world.diag.ground_clamped.insert(id, false);
        world.diag.ground_clearance_m.insert(
            id,
            min_point_clearance(&points, att, pb, r_surf),
        );
        if rigid.had_support_phase {
            rigid.separated_ticks = rigid.separated_ticks.saturating_add(1);
            if rigid.separated_ticks >= self.cfg.contact_release_ticks {
                rigid.had_support_phase = false;
                rigid.support_ticks = 0;
                rigid.landed_reported = false;
                if let Some(e) = world.state.get_mut(id) {
                    e.landed = false;
                }
                world.emit(
                    kinds::LIFTOFF,
                    "ground",
                    Some(id),
                    "left the surface",
                    json!({
                        "body": body.name,
                        "speed_m_s": vb.norm(),
                        "altitude_m": r_center - r_surf,
                        "airborne_ticks": rigid.separated_ticks,
                    }),
                );
            }
        }
        self.state.rigid.insert(id, rigid);
    }

    /// Run sequential-impulse solve, apply position correction and commit frame state.
    /// Returns (frame_old, frame_new, pb_new, vb_new_world, wb_new_body).
    #[allow(clippy::too_many_arguments)]
    fn solve_and_apply(
        &self,
        world: &mut World,
        dt: f64,
        body: &crate::frames::FrameNode,
        r_surf: f64,
        id: EntityId,
        frame: FrameId,
        e0: &Entity,
        att: Quat,
        pb: Vec3,
        vb: Vec3,
        w_body0: Vec3,
        inv_m: f64,
        inv_i: &Mat3,
        contacts: &mut Vec<ContactPoint>,
    ) -> (Vec3, Vec3, Vec3, Vec3, Vec3) {
        let _ = (r_surf, body);
        let mut v_b = att.rotate_vec_inv(vb);
        let mut w_b = w_body0;
        let static_mu = self.cfg.static_mu();
        let dynamic_mu = self.cfg.dynamic_mu();
        for _iter in 0..self.cfg.max_contact_iterations {
            let mut max_change = 0.0_f64;
            for c in contacts.iter_mut() {
                // Normal impulse (non-negative accumulated, target restitution velocity).
                let vp = v_b + w_b.cross(c.r_b);
                let vn = vp.dot(c.n_b);
                let kn = effective_mass(inv_m, inv_i, c.r_b, c.n_b);
                let dj = -(vn - c.target_vn) / kn;
                let new_jn = (c.jn + dj).max(0.0);
                let djn = new_jn - c.jn;
                if djn != 0.0 {
                    c.jn = new_jn;
                    let imp = c.n_b * djn;
                    v_b += imp * inv_m;
                    w_b += inv_i.mul_vec(c.r_b.cross(imp));
                    max_change = max_change.max(djn.abs());
                }
                // Coulomb friction (2-D tangent basis, cone clamp |jt| <= mu * jn).
                if c.jn > 0.0 {
                    let vp = v_b + w_b.cross(c.r_b);
                    let vt1 = vp.dot(c.t1_b);
                    let vt2 = vp.dot(c.t2_b);
                    let slip = (vt1 * vt1 + vt2 * vt2).sqrt();
                    let mu = if slip < self.cfg.static_friction_speed_m_s {
                        static_mu
                    } else {
                        dynamic_mu
                    };
                    if mu > 0.0 {
                        let k1 = effective_mass(inv_m, inv_i, c.r_b, c.t1_b);
                        let k2 = effective_mass(inv_m, inv_i, c.r_b, c.t2_b);
                        let dj1 = -vt1 / k1;
                        let dj2 = -vt2 / k2;
                        let mut n1 = c.jt1 + dj1;
                        let mut n2 = c.jt2 + dj2;
                        let lim = mu * c.jn;
                        let mag = (n1 * n1 + n2 * n2).sqrt();
                        if mag > lim && mag > 1e-15 {
                            let s = lim / mag;
                            n1 *= s;
                            n2 *= s;
                        }
                        let d1 = n1 - c.jt1;
                        let d2 = n2 - c.jt2;
                        c.jt1 = n1;
                        c.jt2 = n2;
                        if d1 != 0.0 || d2 != 0.0 {
                            let imp = c.t1_b * d1 + c.t2_b * d2;
                            v_b += imp * inv_m;
                            w_b += inv_i.mul_vec(c.r_b.cross(imp));
                            max_change = max_change.max(d1.abs() + d2.abs());
                        }
                    }
                }
            }
            if !finite_vec(v_b) || !finite_vec(w_b) {
                // Defensive NaN guard: fall back to rest state rather than poisoning the world.
                v_b = Vec3::ZERO;
                w_b = Vec3::ZERO;
                break;
            }
            if max_change < 1e-7 {
                break;
            }
        }
        // Position correction: remove penetration beyond slop along deepest contact normal.
        let mut pb_new = pb;
        if let Some(deepest) = contacts.iter().max_by(|a, b| a.pen.partial_cmp(&b.pen).unwrap_or(std::cmp::Ordering::Equal)) {
            if deepest.pen > self.cfg.contact_slop_m {
                let corr = (deepest.pen - self.cfg.contact_slop_m) * self.cfg.position_correction_fraction;
                let n_world = att.rotate_vec(deepest.n_b).normalized();
                pb_new += n_world * corr;
            }
        }
        let vb_new_world = att.rotate_vec(v_b);
        if !finite_vec(vb_new_world) || !finite_vec(w_b) || !finite_vec(pb_new) {
            return (e0.frame_pos(), e0.frame_pos(), pb, Vec3::ZERO, Vec3::ZERO);
        }
        let (p_ent_new, v_ent_new) = world.frames.transform_state(self.body, frame, pb_new, vb_new_world);
        let dv = v_ent_new - e0.body.vel;
        if let Some(e) = world.state.get_mut(id) {
            e.set_frame_pos(p_ent_new);
            e.body.vel = v_ent_new;
            e.body.ang_vel = w_b;
        }
        if dv.norm_sq() > 0.0 {
            // Spread single-tick impact impulses over a short structural load window so a
            // 0.5-1 m/s soft touchdown does not look like a joint-shattering shock, while
            // 15+ m/s impacts still exceed joint break forces.
            let denom = dt.max(1e-9).max(self.cfg.structural_load_duration_s);
            world.add_load_accel(id, dv / denom);
        }
        (e0.frame_pos(), p_ent_new, pb_new, vb_new_world, w_b)
    }

    /// Convert solved contact impulses into per-part HP damage, destroyed-part events, tank
    /// explosions and secondary radial impulse/damage. Never poisons finite state.
    fn apply_contact_damage(
        &mut self,
        world: &mut World,
        dt: f64,
        body: &crate::frames::FrameNode,
        id: EntityId,
        contacts: &[ContactPoint],
    ) {
        // v4 HP/explosion applies to native v4 MVP craft; legacy fixtures without any
        // mvp_visible part keep their bit-compatible v3 ground behaviour.
        let is_v4_mvp = world
            .state
            .get(id)
            .and_then(|e| e.assembly.as_ref())
            .map(|a| a.parts.iter().any(|p| p.mvp_visible))
            .unwrap_or(false);
        if !is_v4_mvp {
            return;
        }
        let mut damages: BTreeMap<(EntityId, u32), f64> = BTreeMap::new();
        for c in contacts {
            let Some(uid) = c.part_uid else { continue };
            if c.jn <= 0.0 || !c.jn.is_finite() {
                continue;
            }
            let approach = (-c.vn0).max(0.0);
            if !approach.is_finite() || approach <= self.cfg.damage_min_impact_speed_m_s {
                continue;
            }
            let energy = 0.5 * c.jn * approach;
            if !energy.is_finite() || energy <= 0.0 {
                continue;
            }
            let dmg = energy / self.cfg.damage_energy_per_hp_j;
            if dmg.is_finite() && dmg > 0.0 {
                *damages.entry((id, uid)).or_insert(0.0) += dmg;
            }
        }
        if damages.is_empty() {
            return;
        }
        let _ = dt;
        self.apply_damage_queue(world, body, damages, "ground_impact");
    }

    fn apply_damage_queue(
        &mut self,
        world: &mut World,
        body: &crate::frames::FrameNode,
        mut queue: BTreeMap<(EntityId, u32), f64>,
        cause: &str,
    ) {
        let mut touched: std::collections::BTreeSet<EntityId> = std::collections::BTreeSet::new();
        let mut guard = 0usize;
        while !queue.is_empty() && guard < 256 {
            guard += 1;
            let Some(((eid, uid), dmg)) = queue.iter().next().map(|(k, v)| (*k, *v)) else {
                break;
            };
            queue.remove(&(eid, uid));
            if !dmg.is_finite() || dmg <= 0.0 {
                continue;
            }
            let Some(e_now) = world.state.get(eid).cloned() else { continue };
            let Some(asm) = e_now.assembly.as_ref() else { continue };
            let root_pos = assembly_root_pos(asm);
            let Some(part) = asm.parts.iter().find(|p| p.uid == uid) else { continue };
            if part.destroyed || (part.hp <= 0.0 && part.max_hp > 0.0) {
                continue;
            }
            let old_hp = part.hp;
            let new_hp = (old_hp - dmg).max(0.0);
            let applied = old_hp - new_hp;
            let max_hp = part.max_hp;
            let def = part.def.clone();
            let kind = part.kind.clone();
            let part_local = crate::v4::legacy_to_v4(part.pos_local - root_pos);
            let part_world = {
                let p_world = e_now.frame_pos() + e_now.body.attitude.rotate_vec(part.pos_local);
                let (pb, _) = world.frames.transform_state(e_now.frame, self.body, p_world, Vec3::ZERO);
                pb
            };
            let now_destroyed = new_hp <= 1e-9;
            let mut remaining_prop = 0.0_f64;
            let mut exploded = false;
            let mut explosion_radius = 0.0_f64;
            let mut explosion_energy = 0.0_f64;
            let mut explosion_impulse = 0.0_f64;
            if let Some(e_mut) = world.state.get_mut(eid) {
                if let Some(a_mut) = e_mut.assembly.as_mut() {
                    if let Some(p_mut) = a_mut.parts.iter_mut().find(|p| p.uid == uid) {
                        p_mut.hp = new_hp;
                        if now_destroyed {
                            p_mut.destroyed = true;
                            remaining_prop = p_mut
                                .resources
                                .values()
                                .map(|r| r.amount.max(0.0) * r.density)
                                .sum();
                            for r in p_mut.resources.values_mut() {
                                r.amount = 0.0;
                            }
                        }
                    }
                }
            }
            touched.insert(eid);
            if applied > 1e-9 {
                world.emit(
                    kinds::PART_DAMAGED,
                    "ground",
                    Some(eid),
                    format!("part uid {uid} ({def}) damaged"),
                    json!({
                        "uid": uid,
                        "def": def,
                        "hp": new_hp,
                        "max_hp": max_hp,
                        "damage": applied,
                        "cause": cause,
                    }),
                );
            }
            if !now_destroyed {
                continue;
            }
            world.emit(
                kinds::PART_DESTROYED,
                "ground",
                Some(eid),
                format!("part uid {uid} ({def}) destroyed"),
                json!({
                    "uid": uid,
                    "def": def,
                    "cause": cause,
                    "position_local_m": part_local.to_array(),
                }),
            );
            let res_like = asm.parts.iter().find(|p| p.uid == uid)
                .map(|p| p.kind == "tank" || p.resources.values().any(|r| r.capacity > 0.0))
                .unwrap_or(false);
            let chain = self.state.explosion_chain.get(&eid).copied().unwrap_or((0, 0));
            let tick = world.tick;
            let allowed = remaining_prop > 1e-6
                && (kind == "tank" || res_like)
                && chain.0 < self.cfg.explosion_max_chain
                && (chain.0 == 0 || tick.saturating_sub(chain.1) >= self.cfg.explosion_chain_interval_ticks);
            if allowed {
                explosion_energy = (remaining_prop * self.cfg.explosion_energy_per_kg_j).max(0.0);
                if explosion_energy.is_finite() && explosion_energy > 0.0 {
                    explosion_radius = (2.0 * (explosion_energy / 1.0e6).powf(1.0 / 3.0)).clamp(0.5, 500.0);
                    // Blast impulse coupling: J = 6e-5 * sqrt(2 m E). This conserves the
                    // spherical-blast scaling while capping the near-field specific impulse
                    // at 30 m/s below so debris can survive and settle under gravity.
                    explosion_impulse = (6.0e-5 * (2.0 * remaining_prop * explosion_energy).sqrt()).max(0.0);
                    if explosion_impulse.is_finite() {
                        exploded = true;
                    }
                }
                self.state.explosion_chain.insert(eid, (chain.0 + 1, tick));
            }
            if exploded {
                world.emit(
                    kinds::EXPLOSION,
                    "ground",
                    Some(eid),
                    format!("tank uid {uid} exploded"),
                    json!({
                        "uid": uid,
                        "def": def,
                        "position_local_m": part_local.to_array(),
                        "radius_m": explosion_radius,
                        "propellant_mass_kg": remaining_prop,
                        "energy_j": explosion_energy,
                        "blast_impulse_n_s": explosion_impulse,
                    }),
                );
                // Secondary damage to nearby parts on the same entity.
                if let Some(e_now2) = world.state.get(eid) {
                    if let Some(asm2) = &e_now2.assembly {
                        let root2 = assembly_root_pos(asm2);
                        let blast_center_local = part_local;
                        let _ = root2;
                        for other in &asm2.parts {
                            if other.uid == uid || other.destroyed {
                                continue;
                            }
                            let local_v4 = crate::v4::legacy_to_v4(other.pos_local - assembly_root_pos(asm2));
                            let d = (local_v4 - blast_center_local).norm();
                            if d <= explosion_radius {
                                let falloff = (1.0 - d / explosion_radius).clamp(0.0, 1.0);
                                let secondary = 0.35 * other.max_hp * falloff;
                                if secondary > 1e-6 {
                                    *queue.entry((eid, other.uid)).or_insert(0.0) += secondary;
                                }
                            }
                        }
                    }
                }
                // Radial impulse + secondary damage on nearby debris/other entities.
                let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
                let mut impulses: Vec<(EntityId, Vec3, Vec3)> = Vec::new();
                let mut other_damage: Vec<((EntityId, u32), f64)> = Vec::new();
                for oid in ids {
                    if oid == eid {
                        continue;
                    }
                    let Some(oe) = world.state.get(oid) else { continue };
                    let (opb, _) = world.frames.transform_state(oe.frame, self.body, oe.frame_pos(), Vec3::ZERO);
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
                            if op.destroyed { continue; }
                            let op_world = { let pw = oe.frame_pos() + oe.body.attitude.rotate_vec(op.pos_local); let (v, _) = world.frames.transform_state(oe.frame, self.body, pw, Vec3::ZERO); v }; let d_part = (op_world - part_world).norm();
                            if d_part <= explosion_radius {
                                let f2 = (1.0 - d_part / explosion_radius).clamp(0.0, 1.0);
                                let secondary = 0.35 * op.max_hp * f2;
                                if secondary > 1e-6 {
                                    other_damage.push(((oid, op.uid), secondary));
                                }
                            }
                        }
                    }
                }
                for (oid, opb_for_frame, dv_frame) in impulses {
                    let Some(oe) = world.state.get(oid) else { continue };
                    let frame = oe.frame;
                    let (_, dv_ent) = world.frames.transform_state(self.body, frame, opb_for_frame, dv_frame);
                    if let Some(oe_mut) = world.state.get_mut(oid) {
                        let v = oe_mut.body.vel + dv_ent;
                        if v.is_finite() {
                            oe_mut.body.vel = v;
                        }
                    }
                    let _ = body;
                }
                for (key, v) in other_damage {
                    *queue.entry(key).or_insert(0.0) += v;
                }
            }
        }
        for eid in touched {
            if let Some(e) = world.state.get_mut(eid) {
                e.refresh_assembly_mass_properties();
            }
        }
    }

    /// Update support counters and emit Landed once the contact state is genuinely stable.
    #[allow(clippy::too_many_arguments)]
    fn finish_support(
        &self,
        world: &mut World,
        body: &crate::frames::FrameNode,
        r_surf: f64,
        id: EntityId,
        att: Quat,
        pb_new: Vec3,
        vb_new: Vec3,
        wb_new: Vec3,
        _points: &[Vec3],
        contact_count: usize,
        rigid: &mut RigidEntityState,
    ) {
        let speed = vb_new.norm();
        let ang_speed = wb_new.norm();
        let r_now = pb_new.norm().max(1e-6);
        let up_world = pb_new / r_now;
        let up_body = att.rotate_vec_inv(up_world);
        let tilt_deg = (-Vec3::Z).dot(up_body).clamp(-1.0, 1.0).acos().to_degrees();
        let quiet = speed <= self.cfg.stable_linear_speed_m_s
            && ang_speed <= self.cfg.stable_angular_speed_rad_s;
        if contact_count >= self.cfg.stable_min_contacts && quiet {
            rigid.support_ticks = rigid.support_ticks.saturating_add(1);
            if !rigid.landed_reported && rigid.support_ticks >= self.cfg.stable_landed_ticks {
                rigid.landed_reported = true;
                if let Some(e) = world.state.get_mut(id) {
                    e.landed = true;
                }
                world.emit(
                    kinds::LANDED,
                    "ground",
                    Some(id),
                    "stable landing",
                    json!({
                        "speed_m_s": speed,
                        "angular_speed_rad_s": ang_speed,
                        "tilt_deg": tilt_deg,
                        "body": body.name,
                        "contact_count": contact_count,
                        "altitude_m": r_now - r_surf,
                    }),
                );
            }
        } else {
            rigid.support_ticks = 0;
            if rigid.landed_reported && speed > self.cfg.stable_linear_speed_m_s * 1.5 {
                rigid.landed_reported = false;
                if let Some(e) = world.state.get_mut(id) {
                    e.landed = false;
                }
            }
        }
    }
}

fn contacts_json(contacts: &[ContactPoint]) -> (Vec<Value>, f64, f64) {
    let mut max_jn = 0.0_f64;
    let mut total_jn = 0.0_f64;
    let mut arr = Vec::with_capacity(contacts.len());
    for c in contacts {
        max_jn = max_jn.max(c.jn);
        total_jn += c.jn;
        let tangent = c.t1_b * c.jt1 + c.t2_b * c.jt2;
        arr.push(json!({
            "part_uid": c.part_uid,
            "part_def": c.part_def,
            "position_local_m": c.position_local_v4.to_array(),
            "position_body_frame_m": c.r_b.to_array(),
            "normal_body_frame": c.n_b.to_array(),
            "penetration_m": c.pen,
            "normal_impulse_n_s": c.jn,
            "tangent_impulse_n_s": tangent.norm(),
            "tangent_impulse_body_n_s": tangent.to_array(),
            "normal_approach_speed_m_s": (-c.vn0).max(0.0),
        }));
    }
    (arr, max_jn, total_jn)
}
