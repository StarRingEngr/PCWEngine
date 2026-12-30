//! Simulation facade: ties World + domains + scheduler + recorder + command bus together.

use crate::builder::PartCatalog;
use crate::command::{AuditLog, Command, Permission, PermissionSet, Query};
use crate::derived::derived_for;
use crate::domain::atmosphere::AtmosphereConfig;
use crate::domain::flight_control;
use crate::domain::ground::GroundConfig;
use crate::domain::propulsion::{operating_point, full_throttle_vacuum_point, STANDARD_GRAVITY};
use crate::domain::{build_domains, DomainModel};
use crate::event::kinds;
use crate::math::Vec3;
use crate::physics::{clamp_speed, time_dilation_factor};
use crate::recorder::{
    replay_recording, Checkpoint, RecordedCommand, Recording, RECORDING_FORMAT,
};
use crate::scenario::Scenario;
use crate::scheduler::{Scheduler, SchedulerConfig, TimeMode};
use crate::stage::activate_next_stage;
use crate::state::{
    diff_entities, hash_state, DeltaSnapshot, Entity, EntityId, FullSnapshot, SparseHistory,
};
use crate::world::World;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::time::Instant;

pub struct Simulation {
    pub scenario: Scenario,
    pub world: World,
    pub scheduler: Scheduler,
    pub domains: Vec<Box<dyn DomainModel>>,
    pub domain_ids: Vec<String>,
    pub history: SparseHistory,
    pub permissions: PermissionSet,
    pub audit: AuditLog,
    /// Active recording session (taken out by RecordStop).
    pub recording: Option<Recording>,
    /// Most recently completed recording.
    pub last_recording: Option<Recording>,
    pub delta_baseline: BTreeMap<EntityId, Entity>,
    /// v5: optional ground config used by lightweight free assembly collision/damage.
    pub free_ground: Option<GroundConfig>,
}

impl Simulation {
    pub fn new(scenario: &Scenario) -> Result<Self, String> {
        scenario.validate()?;
        let frames = scenario.build_frames()?;
        let mut world = World::new(
            frames,
            scenario.dt_core,
            scenario.time_mode,
            scenario.rebase_threshold,
        );
        let domains = build_domains(&scenario.domains, scenario.dt_core, &world.frames)?;
        let domain_ids: Vec<String> = domains.iter().map(|d| d.meta().id).collect();
        // Shared ambient model from the scenario atmosphere domain (Earth defaults if absent).
        if let Some(v) = scenario.domains.get("atmosphere") {
            if v.get("enabled").and_then(|e| e.as_bool()) != Some(false) {
                let acfg: AtmosphereConfig = serde_json::from_value(v.clone())
                    .map_err(|e| format!("atmosphere config: {e}"))?;
                let body = world.frames.find_by_name(&acfg.body).ok_or_else(|| {
                    format!("atmosphere: body frame '{}' not found", acfg.body)
                })?;
                world.ambient.body = Some(body);
                world.ambient.rho0 = acfg.rho0;
                world.ambient.scale_height = acfg.scale_height;
                world.ambient.top_altitude = acfg.top_altitude;
                world.ambient.sea_level_pressure_pa = acfg.sea_level_pressure_pa;
                world.ambient.configured = true;
            }
        }
        let catalog = PartCatalog::builtin();
        for def in &scenario.entities {
            let id = world.state.alloc_id();
            let ent = scenario.build_entity(def, id, &world.frames, &catalog)?;
            let ent_id = world.spawn(ent);
            if let Some(e) = world.state.get_mut(ent_id) {
                e.proper_time = 0.0;
            }
        }
        let free_ground: Option<GroundConfig> = scenario.domains.get("ground").and_then(|v| {
            if v.get("enabled").and_then(|e| e.as_bool()) == Some(false) {
                None
            } else {
                serde_json::from_value::<GroundConfig>(v.clone()).ok()
            }
        });
        // New flight control is enabled per scenario: presence of the domain enables it for all
        // existing entities and gives each a local-ENU zenith default target.
        let has_fc = domain_ids.iter().any(|d| d == "flight_control");
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            let Some(mut e) = world.state.entities.remove(&id) else { continue };
            if has_fc {
                flight_control::init_runtime(&world, &mut e);
            }
            if !e.free_assemblies.is_empty() {
                let q_v4 = flight_control::quat_body_to_enu(&world, &e);
                let q_att_v4 = crate::v4::attitude_legacy_to_v4(q_v4);
                for f in e.free_assemblies.iter_mut() {
                    f.attitude = q_att_v4;
                    f.orientation_legacy = e.body.attitude;
                    f.min_altitude_m = free_min_altitude_with_cfg(&world.frames, free_ground.as_ref(), f)
                        .unwrap_or(0.0);
                }
            }
            world.state.entities.insert(id, e);
        }
        let mut perms = PermissionSet::default();
        for p in &scenario.granted {
            perms.grant(*p, true);
        }
        let min_scale = scenario
            .min_time_scale
            .unwrap_or_else(|| (scenario.initial_time_scale * 1.0e-3).max(1.0e-9));
        let sched_cfg = SchedulerConfig {
            initial_time_scale: scenario.initial_time_scale,
            min_time_scale: min_scale,
            per_tick_budget_us: scenario.per_tick_budget_us,
        };
        let scheduler = Scheduler::new(sched_cfg);
        let history = SparseHistory::new(scenario.history.clone());
        let delta_baseline = world.state.entities.clone();
        let mut audit = AuditLog::default();
        audit.record(
            0,
            "system",
            "load_scenario",
            Permission::ReadOnly,
            true,
            Some(format!("scenario '{}'", scenario.name)),
        );
        Ok(Self {
            scenario: scenario.clone(),
            world,
            scheduler,
            domains,
            domain_ids,
            history,
            permissions: perms,
            audit,
            recording: None,
            last_recording: None,
            delta_baseline,
            free_ground,
        })
    }

    pub fn from_json(json_text: &str) -> Result<Self, String> {
        let sc: Scenario = serde_json::from_str(json_text).map_err(|e| format!("scenario parse: {e}"))?;
        Simulation::new(&sc)
    }

    pub fn from_file(path: &str) -> Result<Self, String> {
        let text = std::fs::read_to_string(path).map_err(|e| format!("read '{path}': {e}"))?;
        Simulation::from_json(&text)
    }

    // ------------------------------------------------------------------ state accessors

    pub fn domain_states(&self) -> BTreeMap<String, Value> {
        self.domains
            .iter()
            .zip(self.domain_ids.iter())
            .map(|(d, id)| (id.clone(), d.save_state()))
            .collect()
    }

    pub fn load_domain_states(&mut self, states: &BTreeMap<String, Value>) -> Result<(), String> {
        for (d, id) in self.domains.iter_mut().zip(self.domain_ids.iter()) {
            if let Some(v) = states.get(id) {
                d.load_state(v)?;
            }
        }
        Ok(())
    }

    pub fn state_hash(&self) -> u64 {
        let ds = self.domain_states();
        hash_state(
            self.world.tick,
            self.world.coord_time,
            &self.world.state.entities,
            &self.world.frames,
            &ds,
        )
    }

    pub fn events_hash(&self) -> u64 {
        self.world.events.hash()
    }

    pub fn telemetry(&self) -> Value {
        json!({
            "scenario": self.scenario.name,
            "tick": self.world.tick,
            "coord_time_s": self.world.coord_time,
            "dt_core_s": self.world.dt_core,
            "time_mode": self.world.time_mode,
            "executed_ticks": self.scheduler.executed_ticks,
            "dropped_ticks": self.scheduler.dropped_ticks,
            "budget_overruns": self.scheduler.budget_overruns,
            "time_scale": self.scheduler.time_scale,
            "requested_time_scale": self.scheduler.requested_scale,
            "paused": self.scheduler.paused,
            "last_tick_wall_us": self.scheduler.last_tick_wall_us,
            "max_tick_wall_us": self.scheduler.max_tick_wall_us,
            "total_wall_us": self.scheduler.total_wall_us,
            "domain_steps": self.scheduler.domain_steps,
            "step_digest": format!("{:016x}", self.scheduler.step_digest),
            "entity_count": self.world.state.len(),
            "event_count": self.world.events.total_emitted,
            "audit_count": self.audit.total_entries,
            "history_frames": self.history.len(),
            "recording_active": self.recording.is_some(),
            "state_hash": format!("{:016x}", self.state_hash()),
            "events_hash": format!("{:016x}", self.events_hash()),
        })
    }

    pub fn full_snapshot(&self) -> FullSnapshot {
        FullSnapshot {
            tick: self.world.tick,
            coord_time: self.world.coord_time,
            entities: self.world.state.entities.values().cloned().collect(),
            frames: self.world.frames.clone(),
            domain_states: self.domain_states(),
            event_count: self.world.events.total_emitted,
        }
    }

    /// Incremental snapshot against the last emitted baseline; updates the baseline.
    pub fn delta_snapshot(&mut self) -> DeltaSnapshot {
        let (upsert, removed) = diff_entities(&self.delta_baseline, &self.world.state.entities);
        self.delta_baseline = self.world.state.entities.clone();
        DeltaSnapshot {
            tick: self.world.tick,
            coord_time: self.world.coord_time,
            upsert,
            removed,
            frames: self.world.frames.clone(),
            domain_states: self.domain_states(),
        }
    }

    /// Restore physical/domain state from a full snapshot (used by tests / LOD / clients).
    pub fn restore_snapshot(&mut self, snap: &FullSnapshot) -> Result<(), String> {
        self.world.tick = snap.tick;
        self.world.coord_time = snap.coord_time;
        self.world.state.entities = snap.entities.iter().map(|e| (e.id, e.clone())).collect();
        let max_id = snap.entities.iter().map(|e| e.id).max().unwrap_or(0);
        self.world.state.next_id = self.world.state.next_id.max(max_id + 1);
        self.world.frames = snap.frames.clone();
        self.load_domain_states(&snap.domain_states)?;
        self.delta_baseline = self.world.state.entities.clone();
        Ok(())
    }

    // ------------------------------------------------------------------ stepping

    pub fn advance(&mut self, ticks: u64) -> Result<(), String> {
        for _ in 0..ticks {
            self.step_one_tick()?;
        }
        Ok(())
    }

    pub fn step_one_tick(&mut self) -> Result<(), String> {
        let start = Instant::now();
        let dt_core = self.world.dt_core;
        let next_tick = self.world.tick + 1;
        self.world.tick = next_tick;
        self.world.coord_time = next_tick as f64 * dt_core;
        self.world.load_accel.clear();
        self.world.diag.thrust_n.clear();
        self.world.diag.mass_flow_kg_s.clear();
        self.world.diag.engine_active.clear();
        self.world.diag.ground_contact_count.clear();
        self.world.diag.ground_clamped.clear();
        self.world.diag.ground_clearance_m.clear();

        // 1. Scheduled events due at this tick (exact event points).
        let due = self.world.queue.pop_due(next_tick);
        for se in due {
            let tick = self.world.tick;
            self.world.events.emit(
                tick,
                &se.kind,
                &se.source,
                se.entity,
                se.message,
                json!({"scheduled": true, "data": se.data}),
                None,
            );
        }

        // 2. Domains in fixed order, each at an integer tick interval.
        let n = self.domains.len();
        for i in 0..n {
            let interval = self.domains[i].interval_ticks().max(1) as u64;
            if next_tick % interval == 0 {
                let dt = interval as f64 * dt_core;
                let id = self.domain_ids[i].clone();
                self.scheduler.record_domain_step(next_tick, &id, dt);
                self.domains[i].step(&mut self.world, dt);
            }
        }

        // 2.5 v7 independent sub-assembly rigid bodies: gravity, per-assembly drag, ground
        // contact with sequential impulses and impact damage (through the unified damage entry).
        if let Some(cfg) = self.free_ground.clone() {
            let body_node: Option<crate::frames::FrameNode> = self
                .world
                .frames
                .find_by_name(&cfg.body)
                .and_then(|bid| self.world.frames.get(bid).ok().cloned());
            crate::structural::step_free_assemblies(&mut self.world, Some(&cfg), dt_core);
            // 2.6 v7 assembly-vs-assembly collision (primary vs free, free vs free).
            crate::structural::resolve_assembly_collisions(&mut self.world, Some(&cfg), body_node.as_ref());
        }

        // 3. Rigid body attitude kinematics.
        let ids: Vec<EntityId> = self.world.state.entities.keys().copied().collect();
        for id in &ids {
            if let Some(e) = self.world.state.get_mut(*id) {
                if e.body.ang_vel.norm_sq() > 0.0 {
                    e.body.attitude = e.body.attitude.integrate_body(e.body.ang_vel, dt_core);
                }
            }
        }

        // 4. Hard relativistic speed limit v < c (both single and multiplayer).
        for id in &ids {
            let v = match self.world.state.get(*id) {
                Some(e) => e.body.vel,
                None => continue,
            };
            if let Some(clamped) = clamp_speed(v) {
                let before = v.norm();
                let after = clamped.norm();
                if let Some(e) = self.world.state.get_mut(*id) {
                    e.body.vel = clamped;
                }
                self.world.emit(
                    kinds::SPEED_CLAMPED,
                    "simcore",
                    Some(*id),
                    format!("velocity {before:.6e} m/s exceeds limit; clamped to {after:.6e} m/s"),
                    json!({"speed_before_m_s": before, "speed_after_m_s": after, "c_m_s": crate::physics::C}),
                );
            }
        }

        // 5. Proper time vs coordinate time.
        match self.world.time_mode {
            TimeMode::Multiplayer => {
                let ct = self.world.coord_time;
                for id in &ids {
                    if let Some(e) = self.world.state.get_mut(*id) {
                        e.proper_time = ct;
                    }
                }
            }
            TimeMode::SinglePlayer => {
                for id in &ids {
                    let (mu, r_central, speed) = match self.world.state.get(*id) {
                        Some(e) => {
                            let (mu, r) = self.central_distance(e);
                            (mu, r, e.body.vel.norm())
                        }
                        None => continue,
                    };
                    let factor = time_dilation_factor(mu, r_central, speed);
                    if let Some(e) = self.world.state.get_mut(*id) {
                        e.proper_time += dt_core * factor;
                    }
                }
            }
        }

        // 6. Frame SOI switches and local origin rebasing.
        self.update_frames();
        self.rebase_locals();
        self.world.record_trajectory_sample();

        // 7. Scheduler wall-clock accounting and budget throttling (never drops steps).
        let wall_us = start.elapsed().as_secs_f64() * 1.0e6;
        let over = self.scheduler.note_tick_wall(wall_us);
        if over {
            let ts = self.scheduler.time_scale;
            let budget = self.scheduler.cfg.per_tick_budget_us;
            self.world.emit(
                kinds::BUDGET_THROTTLED,
                "scheduler",
                None,
                format!("tick compute over budget ({wall_us:.1} us); wall-clock rate reduced to {ts:.4}x"),
                json!({"tick": next_tick, "elapsed_us": wall_us, "budget_us": budget, "time_scale": ts}),
            );
        }

        // 8. Sparse history on demand.
        if self.history.should_capture(next_tick) {
            let snap = self.full_snapshot();
            self.history.capture(snap);
        }

        // 9. Recording checkpoint.
        if self.recording.is_some() {
            let interval = self
                .recording
                .as_ref()
                .map(|r| r.checkpoint_interval.max(1))
                .unwrap_or(1);
            if next_tick % interval == 0 {
                let sh = self.state_hash();
                let eh = self.events_hash();
                if let Some(rec) = self.recording.as_mut() {
                    rec.checkpoints.push(Checkpoint {
                        tick: next_tick,
                        state_hash: sh,
                        events_hash: eh,
                    });
                }
            }
        }
        Ok(())
    }

    /// Legacy v5 single-assembly grounded step kept for reference; v7/free-body integration
    /// now goes through `crate::structural::step_free_assemblies`.
    #[allow(dead_code)]
    fn step_free_assemblies(&mut self, dt_core: f64) {
        let Some(cfg) = self.free_ground.clone() else { return; };
        let ids: Vec<EntityId> = self.world.state.entities.keys().copied().collect();
        let tick = self.world.tick;
        let mut pending_events: Vec<(EntityId, String, String, Value)> = Vec::new();
        for id in ids {
            let Some(mut e) = self.world.state.entities.remove(&id) else { continue };
            if e.free_assemblies.is_empty() {
                self.world.state.entities.insert(id, e);
                continue;
            }
            for f in e.free_assemblies.iter_mut() {
                if !f.alive {
                    f.min_altitude_m = free_min_altitude_with_cfg(&self.world.frames, Some(&cfg), f)
                        .unwrap_or(f.min_altitude_m);
                    continue;
                }
                if f.on_ground {
                    f.velocity_frame_m_s = Vec3::ZERO;
                    f.min_altitude_m = 0.0;
                    continue;
                }
                let Some(cid) = self.world.frames.central_body(f.frame) else { continue };
                let r_surf = if cfg.surface_radius > 0.0 {
                    cfg.surface_radius
                } else {
                    self.world.frames.get(cid).map(|n| n.radius).unwrap_or(0.0)
                };
                if r_surf <= 0.0 { continue; }
                let accel = self.world.frames.gravity_two_body(f.frame, f.position_frame_m);
                let v_new = f.velocity_frame_m_s + accel * dt_core;
                let mut p_new = f.position_frame_m + v_new * dt_core;
                let min_alt = free_min_altitude_at(f, p_new, r_surf);
                if min_alt <= 1e-4 {
                    let rmag = p_new.norm();
                    let radial = if rmag > 1e-9 { p_new / rmag } else { Vec3::new(1.0, 0.0, 0.0) };
                    let penetration = (-min_alt).max(0.0);
                    if penetration > 0.0 {
                        p_new = p_new + radial * penetration;
                    }
                    let impact_speed = (-v_new.dot(radial)).max(0.0);
                    f.position_frame_m = p_new;
                    f.velocity_frame_m_s = Vec3::ZERO;
                    f.on_ground = true;
                    f.min_altitude_m = 0.0;
                    if !f.contact_reported {
                        f.contact_reported = true;
                        f.last_ground_event_tick = tick;
                        let base_data = json!({
                            "assembly_id": f.id,
                            "part_uids": f.part_uids,
                            "free_assembly": true,
                            "impact_speed_m_s": impact_speed,
                            "position_frame_m": p_new.to_array(),
                            "min_altitude_m": 0.0,
                        });
                        pending_events.push((
                            id,
                            kinds::GROUND_CONTACT.to_string(),
                            format!("free assembly {} contacted ground at {:.2} m/s", f.id, impact_speed),
                            base_data.clone(),
                        ));
                        if impact_speed > cfg.damage_min_impact_speed_m_s {
                            let total_hp_max: f64 = f
                                .parts
                                .iter()
                                .filter(|p| !p.destroyed && p.hp > 0.0)
                                .map(|p| p.max_hp.max(1.0))
                                .sum();
                            let energy = 0.5 * f.mass_kg.max(0.0) * impact_speed * impact_speed;
                            let dmg_total = energy / cfg.damage_energy_per_hp_j;
                            let n_parts = f.parts.len();
                            for pi in 0..n_parts {
                                let (uid, share, p_max_hp) = {
                                    let p = &f.parts[pi];
                                    if p.destroyed || p.hp <= 0.0 { continue; }
                                    let share = if total_hp_max > 0.0 {
                                        dmg_total * (p.max_hp.max(1.0) / total_hp_max)
                                    } else {
                                        dmg_total
                                    };
                                    (p.uid, share.max(0.0), p.max_hp)
                                };
                                if share <= 0.0 { continue; }
                                let (destroyed_now, hp_after, prop_left) = {
                                    let p = &mut f.parts[pi];
                                    p.hp = (p.hp - share).max(0.0);
                                    if p.hp <= 0.0 {
                                        p.destroyed = true;
                                        p.hp = 0.0;
                                        (true, 0.0, p.propellant_mass_kg)
                                    } else {
                                        (false, p.hp, p.propellant_mass_kg)
                                    }
                                };
                                pending_events.push((
                                    id,
                                    kinds::PART_DAMAGED.to_string(),
                                    format!("free assembly {} part {} damaged by {:.1} HP (impact {:.2} m/s)", f.id, uid, share, impact_speed),
                                    json!({
                                        "assembly_id": f.id,
                                        "part_uids": f.part_uids,
                                        "uid": uid,
                                        "damage": share,
                                        "hp": hp_after,
                                        "max_hp": p_max_hp,
                                        "impact_speed_m_s": impact_speed,
                                        "free_assembly": true,
                                    }),
                                ));
                                if destroyed_now {
                                    pending_events.push((
                                        id,
                                        kinds::PART_DESTROYED.to_string(),
                                        format!("free assembly {} part {} destroyed on impact", f.id, uid),
                                        json!({
                                            "assembly_id": f.id,
                                            "part_uids": f.part_uids,
                                            "uid": uid,
                                            "impact_speed_m_s": impact_speed,
                                            "free_assembly": true,
                                        }),
                                    ));
                                    if prop_left > 0.0 {
                                        let blast_energy = prop_left * cfg.explosion_energy_per_kg_j;
                                        let radius = (2.0 * (blast_energy / 1.0e6).powf(1.0 / 3.0)).clamp(0.5, 500.0);
                                        {
                                            let p = &mut f.parts[pi];
                                            p.propellant_mass_kg = 0.0;
                                            p.propellant_capacity_kg = 0.0;
                                        }
                                        pending_events.push((
                                            id,
                                            kinds::EXPLOSION.to_string(),
                                            format!("free assembly {} tank part {} exploded (radius {:.1} m)", f.id, uid, radius),
                                            json!({
                                                "assembly_id": f.id,
                                                "part_uids": f.part_uids,
                                                "uid": uid,
                                                "energy_j": blast_energy,
                                                "radius_m": radius,
                                                "free_assembly": true,
                                            }),
                                        ));
                                        // One-pass nearby blast damage inside this free assembly.
                                        let blast_damage = (0.25 * blast_energy / cfg.damage_energy_per_hp_j).max(1.0);
                                        let center_local = f.parts[pi].local_position_craft_m;
                                        for qi in 0..n_parts {
                                            if qi == pi { continue; }
                                            let (quid, qdist) = {
                                                let q = &f.parts[qi];
                                                if q.destroyed || q.hp <= 0.0 { continue; }
                                                (q.uid, (q.local_position_craft_m - center_local).norm())
                                            };
                                            if qdist <= radius {
                                                let (qdestroyed, qhp) = {
                                                    let q = &mut f.parts[qi];
                                                    q.hp = (q.hp - blast_damage).max(0.0);
                                                    if q.hp <= 0.0 {
                                                        q.destroyed = true;
                                                        q.hp = 0.0;
                                                        (true, 0.0)
                                                    } else {
                                                        (false, q.hp)
                                                    }
                                                };
                                                pending_events.push((
                                                    id,
                                                    kinds::PART_DAMAGED.to_string(),
                                                    format!("free assembly {} part {} hit by blast {:.1} HP", f.id, quid, blast_damage),
                                                    json!({
                                                        "assembly_id": f.id,
                                                        "part_uids": f.part_uids,
                                                        "uid": quid,
                                                        "damage": blast_damage,
                                                        "hp": qhp,
                                                        "free_assembly": true,
                                                    }),
                                                ));
                                                if qdestroyed {
                                                    pending_events.push((
                                                        id,
                                                        kinds::PART_DESTROYED.to_string(),
                                                        format!("free assembly {} part {} destroyed by blast", f.id, quid),
                                                        json!({
                                                            "assembly_id": f.id,
                                                            "part_uids": f.part_uids,
                                                            "uid": quid,
                                                            "free_assembly": true,
                                                        }),
                                                    ));
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                            let alive_parts: Vec<&crate::state::FreePartRuntime> = f
                                .parts
                                .iter()
                                .filter(|p| !p.destroyed && p.hp > 0.0)
                                .collect();
                            if alive_parts.is_empty() {
                                f.alive = false;
                                f.mass_kg = 0.0;
                                f.dry_mass_kg = 0.0;
                            } else {
                                let dry: f64 = alive_parts.iter().map(|p| p.dry_mass_kg).sum();
                                let prop: f64 = alive_parts.iter().map(|p| p.propellant_mass_kg.max(0.0)).sum();
                                f.dry_mass_kg = dry;
                                f.mass_kg = dry + prop;
                            }
                        }
                    }
                } else {
                    f.velocity_frame_m_s = v_new;
                    f.position_frame_m = p_new;
                    f.min_altitude_m = min_alt.max(0.0);
                }
            }
            self.world.state.entities.insert(id, e);
        }
        for (ent, kind, msg, data) in pending_events {
            self.world.emit(&kind, "ground", Some(ent), msg, data);
        }
    }

    fn central_distance(&self, e: &Entity) -> (f64, f64) {
        match self.world.frames.central_body(e.frame) {
            Some(cid) => {
                let mu = self.world.frames.get(cid).map(|n| n.mu).unwrap_or(0.0);
                let r = if cid == e.frame {
                    e.frame_pos().norm()
                } else {
                    let off = self
                        .world
                        .frames
                        .origin_in(e.frame, cid)
                        .map(|x| x.0)
                        .unwrap_or(Vec3::ZERO);
                    (e.frame_pos() + off).norm()
                };
                (mu, r)
            }
            None => (0.0, f64::INFINITY),
        }
    }

    fn update_frames(&mut self) {
        let ids: Vec<EntityId> = self.world.state.entities.keys().copied().collect();
        struct Switch {
            id: EntityId,
            from: crate::frames::FrameId,
            to: crate::frames::FrameId,
            p_new: Vec3,
            v_new: Vec3,
            err_p: f64,
            err_v: f64,
        }
        let mut switches: Vec<Switch> = Vec::new();
        for id in &ids {
            let Some(e) = self.world.state.get(*id) else {
                continue;
            };
            let frame = e.frame;
            let p = e.frame_pos();
            let v = e.body.vel;
            let (nf, _np) = self.world.frames.resolve_soi(frame, p);
            if nf != frame {
                let (p_new, v_new) = self.world.frames.transform_state(frame, nf, p, v);
                let (p_before_root, v_before_root) =
                    self.world.frames.transform_state(frame, 0, p, v);
                let (p_after_root, v_after_root) =
                    self.world.frames.transform_state(nf, 0, p_new, v_new);
                switches.push(Switch {
                    id: *id,
                    from: frame,
                    to: nf,
                    p_new,
                    v_new,
                    err_p: (p_after_root - p_before_root).norm(),
                    err_v: (v_after_root - v_before_root).norm(),
                });
            }
        }
        for s in switches {
            if let Some(e) = self.world.state.get_mut(s.id) {
                e.frame = s.to;
                e.local_anchor = Vec3::ZERO;
                e.body.pos = s.p_new;
                e.body.vel = s.v_new;
            }
            let from_name = self
                .world
                .frames
                .get(s.from)
                .map(|n| n.name.clone())
                .unwrap_or_default();
            let to_name = self
                .world
                .frames
                .get(s.to)
                .map(|n| n.name.clone())
                .unwrap_or_default();
            self.world.emit(
                kinds::FRAME_SWITCH,
                "framegraph",
                Some(s.id),
                format!("frame switch {from_name} -> {to_name}"),
                json!({
                    "from_frame": s.from, "from_name": from_name,
                    "to_frame": s.to, "to_name": to_name,
                    "position_in_new_frame_m": s.p_new.to_array(),
                    "continuity_error_m": s.err_p,
                    "continuity_error_m_s": s.err_v,
                }),
            );
        }
    }

    fn rebase_locals(&mut self) {
        let threshold = self.world.rebase_threshold;
        let mut rebased: Vec<(EntityId, Vec3)> = Vec::new();
        for (id, e) in self.world.state.entities.iter_mut() {
            let p = e.body.pos;
            if p.norm() > threshold {
                e.local_anchor += p;
                e.body.pos = Vec3::ZERO;
                rebased.push((*id, e.local_anchor));
            }
        }
        for (id, anchor) in rebased {
            self.world.emit(
                kinds::LOCAL_REBASE,
                "framegraph",
                Some(id),
                "local coordinate origin rebased",
                json!({"new_local_anchor_m": anchor.to_array(), "threshold_m": threshold}),
            );
        }
    }

    // ------------------------------------------------------------------ command bus

    pub fn grant_permission(&mut self, p: Permission, on: bool) {
        self.permissions.grant(p, on);
    }

    pub fn execute(&mut self, source: &str, cmd: Command) -> Result<Value, String> {
        let source = if source.trim().is_empty() {
            "ai:unknown"
        } else {
            source
        };
        let perm = cmd.required_permission();
        let tick = self.world.tick;

        let mut deny: Option<String> = None;
        // Human/scenario sources are the authority for permission grants and do not need the
        // Config permission themselves (otherwise no fresh session could ever grant it).
        if matches!(cmd, Command::GrantPermission { .. }) {
            if !(source.starts_with("human") || source.starts_with("scenario")) {
                deny = Some("only human sources may grant or revoke permissions".to_string());
            }
        } else if !self.permissions.contains(perm) {
            deny = Some(format!(
                "permission '{}' not granted (AI default: read_only + control)",
                perm.as_str()
            ));
        }
        if matches!(cmd, Command::LoadScenario { .. }) && self.recording.is_some() {
            deny = Some("cannot load a scenario while recording; stop recording first".to_string());
        }
        if let Some(reason) = deny {
            self.audit.record(
                tick,
                source,
                cmd.name(),
                perm,
                false,
                Some(reason.clone()),
            );
            return Err(format!("PermissionDenied: {reason}"));
        }

        if self.recording.is_some() && !cmd.is_flow_control() {
            let rc = RecordedCommand {
                tick,
                source: source.to_string(),
                permissions: self.permissions.clone(),
                command: cmd.clone(),
            };
            if let Some(rec) = self.recording.as_mut() {
                rec.commands.push(rc);
            }
        }

        let result = self.apply_command(source, cmd.clone());
        let (allowed, detail) = match &result {
            Ok(_) => (true, None),
            Err(e) => (false, Some(e.clone())),
        };
        self.audit
            .record(tick, source, cmd.name(), perm, allowed, detail);
        result
    }

    fn apply_command(&mut self, _source: &str, cmd: Command) -> Result<Value, String> {
        match cmd {
            Command::Step { ticks } => {
                if ticks > 10_000_000_000 {
                    return Err("step: ticks out of range".to_string());
                }
                self.advance(ticks)?;
                Ok(json!({
                    "ticks_advanced": ticks,
                    "tick": self.world.tick,
                    "coord_time_s": self.world.coord_time,
                    "state_hash": format!("{:016x}", self.state_hash()),
                }))
            }
            Command::Pause => {
                self.scheduler.paused = true;
                Ok(json!({"paused": true}))
            }
            Command::Resume => {
                self.scheduler.paused = false;
                Ok(json!({"paused": false}))
            }
            Command::SetTimeScale { scale } => {
                self.scheduler.set_time_scale(scale)?;
                Ok(json!({"time_scale": self.scheduler.time_scale, "requested_scale": self.scheduler.requested_scale}))
            }
            Command::LoadScenario { scenario } => {
                let new_sim = Simulation::new(&scenario)?;
                let name = new_sim.scenario.name.clone();
                *self = new_sim;
                Ok(json!({"loaded": name, "entities": self.world.state.len(), "dt_core": self.world.dt_core}))
            }
            Command::SendInput {
                entity,
                throttle,
                pitch,
                yaw,
                roll,
            } => {
                let e = self
                    .world
                    .state
                    .get_mut(entity)
                    .ok_or_else(|| format!("entity {entity} does not exist"))?;
                // v7: when the primary controller is destroyed there is no controlled assembly;
                // pilot inputs are ignored with an explicit reason instead of silently arming thrust.
                let has_controller_model = e.tag_bool("controller_destroyed", false)
                    || e
                        .assembly
                        .as_ref()
                        .map(|a| {
                            a.parts.iter().any(|p| {
                                p.kind == "controller" || (p.category == "command" && !p.def.contains("crew"))
                            })
                        })
                        .unwrap_or(false);
                if has_controller_model && e.controlled_assembly_id().is_none() {
                    return Err(
                        "send_input ignored: no controlled assembly (primary controller destroyed)"
                            .to_string(),
                    );
                }
                if let Some(t) = throttle {
                    if !(0.0..=1.0).contains(&t) || !t.is_finite() {
                        return Err("send_input: throttle must be in 0..=1".to_string());
                    }
                    e.control.throttle = t;
                }
                for (val, name) in [
                    (pitch, "pitch"),
                    (yaw, "yaw"),
                    (roll, "roll"),
                ] {
                    if let Some(v) = val {
                        if !(-1.0..=1.0).contains(&v) || !v.is_finite() {
                            return Err(format!("send_input: {name} must be in -1..=1"));
                        }
                    }
                }
                if let Some(v) = pitch {
                    e.control.pitch = v;
                }
                if let Some(v) = yaw {
                    e.control.yaw = v;
                }
                if let Some(v) = roll {
                    e.control.roll = v;
                }
                Ok(json!({"entity": entity, "control": e.control}))
            }
            Command::ActivateNextStage { entity } => activate_next_stage(&mut self.world, entity),
            Command::SetAttitudeTarget {
                entity,
                frame,
                azimuth_deg,
                elevation_deg,
                roll_deg,
            } => {
                let (az, el, roll_req) =
                    flight_control::validate_attitude_request(&frame, azimuth_deg, elevation_deg, roll_deg)?;
                let (roll, q, prev_q) = {
                    let e = self
                        .world
                        .state
                        .get_mut(entity)
                        .ok_or_else(|| format!("entity {entity} does not exist"))?;
                    let Some(fc) = e.flight_control.as_mut() else {
                        return Err(format!(
                            "set_attitude_target: flight control is not enabled for entity {entity} (legacy scenario); load a scenario with the flight_control domain"
                        ));
                    };
                    let roll = roll_req.unwrap_or(fc.target.roll_deg);
                    let q = flight_control::target_quat_from_az_el_roll(az, el, roll);
                    let prev_q = flight_control::array_to_quat(fc.target.quat_body_to_frame);
                    let qc = flight_control::quat_sign_continuous(q, prev_q);
                    fc.target.frame = "local_enu".to_string();
                    fc.target.azimuth_deg = az;
                    fc.target.elevation_deg = el;
                    fc.target.roll_deg = roll;
                    fc.target.quat_body_to_frame = flight_control::quat_to_array(qc);
                    (roll, qc, prev_q)
                };
                let _ = prev_q;
                let e = self.world.state.get(entity).unwrap();
                let (_, err_deg) = flight_control::attitude_error_body(&self.world, e, q);
                if let Some(fc) = self
                    .world
                    .state
                    .get_mut(entity)
                    .and_then(|e| e.flight_control.as_mut())
                {
                    fc.attitude_error_deg = err_deg;
                }
                Ok(json!({
                    "entity": entity,
                    "target": {
                        "frame": "local_enu",
                        "azimuth_deg": az,
                        "elevation_deg": el,
                        "roll_deg": roll,
                        "quat_body_to_frame": flight_control::quat_to_array(q),
                    },
                    "attitude_error_deg": err_deg
                }))
            }
            Command::SetState {
                entity,
                pos,
                vel,
                mass,
                attitude,
                ang_vel,
            } => {
                let e = self
                    .world
                    .state
                    .get_mut(entity)
                    .ok_or_else(|| format!("entity {entity} does not exist"))?;
                if let Some(p) = pos {
                    if !p.is_finite() {
                        return Err("set_state: pos must be finite".to_string());
                    }
                    e.local_anchor = Vec3::ZERO;
                    e.body.pos = p;
                }
                if let Some(v) = vel {
                    if !v.is_finite() {
                        return Err("set_state: vel must be finite".to_string());
                    }
                    e.body.vel = v;
                }
                if let Some(m) = mass {
                    if !(m > 0.0) || !m.is_finite() {
                        return Err("set_state: mass must be positive".to_string());
                    }
                    e.body.set_total_mass(m);
                }
                if let Some(q) = attitude {
                    e.body.attitude = q.normalize();
                }
                if let Some(w) = ang_vel {
                    if !w.is_finite() {
                        return Err("set_state: ang_vel must be finite".to_string());
                    }
                    e.body.ang_vel = w;
                }
                Ok(json!({
                    "entity": entity,
                    "pos": e.body.pos,
                    "vel": e.body.vel,
                    "mass": e.body.mass,
                }))
            }
            Command::Configure {
                dt_core,
                domains,
                history,
            } => {
                if self.world.tick > 0 {
                    return Err(
                        "configure is only allowed before the first tick; use load_scenario to rebuild"
                            .to_string(),
                    );
                }
                let new_dt = dt_core.unwrap_or(self.world.dt_core);
                if !(new_dt > 0.0) || !new_dt.is_finite() {
                    return Err("configure: dt_core must be positive".to_string());
                }
                self.scenario.dt_core = new_dt;
                self.world.dt_core = new_dt;
                if let Some(d) = domains {
                    for (k, v) in d {
                        if !crate::domain::DOMAIN_ORDER.contains(&k.as_str()) {
                            return Err(format!("configure: unknown domain '{k}'"));
                        }
                        self.scenario.domains.insert(k, v);
                    }
                }
                let new_domains =
                    build_domains(&self.scenario.domains, new_dt, &self.world.frames)?;
                self.domain_ids = new_domains.iter().map(|d| d.meta().id).collect();
                self.domains = new_domains;
                // Rebuild shared ambient model from the current scenario config at tick 0.
                self.world.ambient = crate::world::AmbientModel::default();
                if let Some(v) = self.scenario.domains.get("atmosphere") {
                    if v.get("enabled").and_then(|e| e.as_bool()) != Some(false) {
                        let acfg: AtmosphereConfig = serde_json::from_value(v.clone())
                            .map_err(|e| format!("atmosphere config: {e}"))?;
                        if let Some(body) = self.world.frames.find_by_name(&acfg.body) {
                            self.world.ambient.body = Some(body);
                            self.world.ambient.rho0 = acfg.rho0;
                            self.world.ambient.scale_height = acfg.scale_height;
                            self.world.ambient.top_altitude = acfg.top_altitude;
                            self.world.ambient.sea_level_pressure_pa =
                                acfg.sea_level_pressure_pa;
                            self.world.ambient.configured = true;
                        }
                    }
                }
                let fc_on = self.domain_ids.iter().any(|d| d == "flight_control");
                let ids: Vec<EntityId> = self.world.state.entities.keys().copied().collect();
                if fc_on {
                    for id in ids {
                        if let Some(mut e) = self.world.state.entities.remove(&id) {
                            if e.flight_control.is_none() {
                                flight_control::init_runtime(&self.world, &mut e);
                            }
                            self.world.state.entities.insert(id, e);
                        }
                    }
                } else {
                    for id in ids {
                        if let Some(e) = self.world.state.entities.get_mut(&id) {
                            e.flight_control = None;
                        }
                    }
                }
                if let Some(h) = history {
                    self.scenario.history = h.clone();
                    self.history = SparseHistory::new(h);
                }
                Ok(json!({
                    "dt_core": self.world.dt_core,
                    "domains": self.domain_ids,
                    "history_enabled": self.history.cfg.enabled,
                }))
            }
            Command::RecordStart {
                label,
                checkpoint_interval,
            } => {
                if self.recording.is_some() {
                    return Err("record_start: a recording is already active".to_string());
                }
                if self.world.tick != 0 {
                    return Err("record_start: recording must start at tick 0".to_string());
                }
                let rec = Recording {
                    format: RECORDING_FORMAT.to_string(),
                    label: label.unwrap_or_else(|| "recording".to_string()),
                    scenario: self.scenario.clone(),
                    initial_permissions: self.permissions.clone(),
                    checkpoint_interval: checkpoint_interval.unwrap_or(1).max(1),
                    total_ticks: 0,
                    commands: Vec::new(),
                    checkpoints: vec![Checkpoint {
                        tick: 0,
                        state_hash: self.state_hash(),
                        events_hash: self.events_hash(),
                    }],
                    final_hash: 0,
                    final_events_hash: 0,
                    ended: false,
                };
                self.recording = Some(rec);
                Ok(json!({"recording": true, "checkpoint_interval": self.recording.as_ref().unwrap().checkpoint_interval}))
            }
            Command::RecordStop => {
                let Some(mut rec) = self.recording.take() else {
                    return Err("record_stop: no active recording".to_string());
                };
                rec.total_ticks = self.world.tick;
                rec.final_hash = self.state_hash();
                rec.final_events_hash = self.events_hash();
                rec.ended = true;
                let cp = Checkpoint {
                    tick: rec.total_ticks,
                    state_hash: rec.final_hash,
                    events_hash: rec.final_events_hash,
                };
                if let Some(last) = rec.checkpoints.last_mut() {
                    if last.tick == cp.tick {
                        *last = cp;
                    } else {
                        rec.checkpoints.push(cp);
                    }
                } else {
                    rec.checkpoints.push(cp);
                }
                let summary = json!({
                    "format": rec.format,
                    "label": rec.label,
                    "total_ticks": rec.total_ticks,
                    "checkpoints": rec.checkpoints.len(),
                    "commands": rec.commands.len(),
                    "final_hash": format!("{:016x}", rec.final_hash),
                    "final_events_hash": format!("{:016x}", rec.final_events_hash),
                });
                self.last_recording = Some(rec);
                Ok(summary)
            }
            Command::Replay { recording } => {
                let report = replay_recording(&recording)?;
                serde_json::to_value(report).map_err(|e| e.to_string())
            }
            Command::GrantPermission {
                permission,
                grant,
                reason,
            } => {
                self.permissions.grant(permission, grant);
                Ok(json!({
                    "permission": permission.as_str(),
                    "granted": grant,
                    "reason": reason,
                    "permissions": self.permissions.names(),
                }))
            }
            Command::ScheduleEvent {
                tick,
                kind,
                message,
                data,
            } => {
                if tick < self.world.tick {
                    return Err(format!(
                        "schedule_event: tick {tick} is in the past (current tick {})",
                        self.world.tick
                    ));
                }
                self.world
                    .queue
                    .schedule(tick, &kind, "command", None, message, data);
                Ok(json!({"scheduled_tick": tick, "kind": kind}))
            }
        }
    }

    // ------------------------------------------------------------------ queries

    pub fn query(&mut self, source: &str, q: Query) -> Result<Value, String> {
        match q {
            Query::State { entity } => match entity {
                Some(id) => {
                    let e = self
                        .world
                        .state
                        .get(id)
                        .ok_or_else(|| format!("entity {id} does not exist"))?;
                    serde_json::to_value(e).map_err(|e| e.to_string())
                }
                None => Ok(json!({
                    "tick": self.world.tick,
                    "coord_time_s": self.world.coord_time,
                    "entities": self.world.state.entities.values().collect::<Vec<_>>(),
                })),
            },
            Query::Derived { entity } => derived_for(&self.world, entity),
            Query::Events {
                from_tick,
                to_tick,
                kind,
                entity,
            } => {
                let evs = self
                    .world
                    .events
                    .query(from_tick, to_tick, kind.as_deref(), entity);
                Ok(json!({"count": evs.len(), "events": evs}))
            }
            Query::CausalChain { event_id } => {
                let chain = self.world.events.causal_chain(event_id);
                Ok(json!({"event_id": event_id, "found": !chain.is_empty(), "chain": chain}))
            }
            Query::Snapshot { kind } => match kind.as_str() {
                "full" => serde_json::to_value(self.full_snapshot()).map_err(|e| e.to_string()),
                "delta" => serde_json::to_value(self.delta_snapshot()).map_err(|e| e.to_string()),
                other => Err(format!(
                    "snapshot: unknown kind '{other}' (expected 'full' or 'delta')"
                )),
            },
            Query::History {
                from_tick,
                to_tick,
            } => {
                let frames: Vec<&FullSnapshot> = self
                    .history
                    .frames
                    .iter()
                    .filter(|f| f.tick >= from_tick && f.tick <= to_tick)
                    .collect();
                Ok(json!({
                    "enabled": self.history.cfg.enabled,
                    "interval_ticks": self.history.cfg.interval_ticks,
                    "retained": self.history.len(),
                    "frames": frames,
                }))
            }
            Query::Telemetry => Ok(self.telemetry()),
            Query::Audit { limit } => {
                let total = self.audit.entries.len();
                let start = total.saturating_sub(limit);
                Ok(json!({
                    "total_entries": self.audit.total_entries,
                    "entries": &self.audit.entries[start..],
                }))
            }
            Query::Permissions => Ok(json!({
                "source": source,
                "granted": self.permissions.names(),
                "default_ai": ["read_only", "control"],
            })),
            Query::Capabilities => {
                let loaded: Vec<Value> = self
                    .domains
                    .iter()
                    .zip(self.domain_ids.iter())
                    .map(|(d, id)| {
                        let m = d.meta();
                        json!({
                            "id": id,
                            "name": m.name,
                            "precision": m.precision,
                            "step_hint_s": m.step_hint_s,
                            "interval_ticks": d.interval_ticks(),
                            "verification_refs": m.verification_refs,
                            "description": m.description,
                        })
                    })
                    .collect();
                Ok(json!({
                    "engine": "PCWCore",
                    "time_mode": self.world.time_mode,
                    "dt_core_s": self.world.dt_core,
                    "domains_loaded": loaded,
                    "domain_order": crate::domain::DOMAIN_ORDER,
                    "permissions": self.permissions.names(),
                    "features": [
                        "fixed_step", "snapshots_full_delta", "sparse_history",
                        "recording_replay", "builder", "multiplayer_sync", "c_abi",
                        "native_craft_format", "multi_engine", "nozzle_model",
                        "stage_plan", "flight_control", "parachute_drag",
                        "structure_damage_v7", "breakup_plan_a", "free_assembly_6dof",
                        "assembly_collision", "structural_derived_v7"
                    ],
                }))
            }
            Query::Recording => {
                let rec = self.recording.as_ref().or(self.last_recording.as_ref());
                Ok(match rec {
                    Some(r) => serde_json::to_value(r).map_err(|e| e.to_string())?,
                    None => json!({"recording": null}),
                })
            }
            Query::Models => {
                let loaded: Vec<Value> = self
                    .domains
                    .iter()
                    .map(|d| serde_json::to_value(d.meta()).unwrap_or(Value::Null))
                    .collect();
                let builtin = crate::domain::builtin_model_metas(self.world.dt_core, &self.world.frames);
                Ok(json!({"loaded": loaded, "builtin": builtin}))
            }
            Query::PartCatalog => {
                let cj = crate::builder::PartCatalog::builtin().catalog_json();
                let parts = cj.get("parts").cloned().unwrap_or_else(|| json!([]));
                let count = parts.as_array().map(|a| a.len()).unwrap_or(0);
                Ok(json!({
                    "catalog": "builtin",
                    "count": count,
                    "parts": parts,
                }))
            }
            Query::CraftAnalysis { entity } => self.craft_analysis(entity),
            Query::Trajectory { entity, history_seconds } => {
                self.trajectory_query(entity.unwrap_or(1), history_seconds)
            }
            Query::StagePlan { entity } => {
                let e = self
                    .world
                    .state
                    .get(entity)
                    .ok_or_else(|| format!("entity {entity} does not exist"))?;
                let stages = e.stage_plan.clone().unwrap_or_default();
                Ok(json!({
                    "entity": entity,
                    "current_stage": e.stage_runtime.current_stage,
                    "next_stage": e.stage_runtime.next_stage,
                    "completed": e.stage_runtime.completed,
                    "has_plan": e.stage_plan.is_some(),
                    "stages": stages,
                }))
            }
        }
    }

    /// Read-only vessel design analysis. All values are derived in the core from the entity's
    /// assembly / catalog / propulsion parameters; the UI must not recompute physics.
    ///
    /// Definitions:
    /// - `wet_mass_kg` = `dry_mass_kg` + full propellant capacity mass (design full-load mass).
    /// - `propellant_kg` = current remaining propellant mass (equals capacity at tick 0).
    /// - `parts[]` = per-part dry / current propellant / capacity / current wet mass, identical
    ///   to the runtime `AssemblyPart` + resource state.
    /// - `total_thrust_vac_n` / `total_thrust_sl_n` = sum over all engines at full throttle
    ///   (vacuum vs ambient sea-level pressure; legacy engines without nozzle data have SL=VAC).
    /// - `isp_vac_s` / `isp_sl_s` = mass-flow-weighted Isp at full throttle.
    /// - `twr_sea_level` = total_thrust_sl_n / (wet_mass_kg * g0).
    /// - `stages[]` = per-stage analysis from `stage_plan` (or one legacy stage when absent);
    ///   because physical separation is not implemented yet, all propellant is assigned to the
    ///   earliest ignition stage and later stages carry zero propellant/delta-v.
    /// v4 ECI trajectory history + two-body prediction and osculating orbit summary.
    fn trajectory_query(&self, entity: EntityId, history_seconds: f64) -> Result<Value, String> {
        let e = self
            .world
            .state
            .get(entity)
            .ok_or_else(|| format!("entity {entity} does not exist"))?;
        let frames = &self.world.frames;
        let body_id = self
            .world
            .ambient_body_for(e)
            .or_else(|| frames.central_body(e.frame))
            .unwrap_or(e.frame);
        let body = frames.get(body_id).map_err(|_| format!("central body {body_id} not found"))?;
        let radius = if body.radius > 0.0 { body.radius } else { crate::v4::EARTH_RADIUS_M };
        let mu = if body.mu > 0.0 { body.mu } else { crate::v4::EARTH_MU_M3_S2 };
        let body_name = body.name.clone();
        let (r0, v0) = frames.transform_state(e.frame, body_id, e.frame_pos(), e.body.vel);
        if !r0.is_finite() || !v0.is_finite() || r0.norm() <= 1e-6 {
            return Err("trajectory: entity state is not finite".to_string());
        }
        let rmag = r0.norm();
        let speed = v0.norm();
        let altitude = rmag - radius;
        let energy = 0.5 * v0.norm_sq() - mu / rmag;
        let evec = (r0 * (v0.norm_sq() - mu / rmag) - v0 * r0.dot(v0)) / mu;
        let ecc = evec.norm();
        let a = if energy.abs() > 1e-18 { -mu / (2.0 * energy) } else { f64::INFINITY };
        let period = if energy < 0.0 && a.is_finite() && a > 0.0 {
            std::f64::consts::TAU * (a * a * a / mu).sqrt()
        } else {
            f64::INFINITY
        };
        let (apo_alt, peri_alt) = if ecc < 1.0 && a.is_finite() && a > 0.0 {
            (Some(a * (1.0 + ecc) - radius), Some(a * (1.0 - ecc) - radius))
        } else {
            (None, None)
        };
        let now = self.world.coord_time;

        // ---- History ----
        let hist_secs = if history_seconds.is_finite() && history_seconds > 0.0 {
            history_seconds.min(100_000.0)
        } else {
            600.0
        };
        let mut history: Vec<Value> = Vec::new();
        let mut last_t: Option<f64> = None;
        if let Some(samples) = self.world.trajectory_history.get(&entity) {
            for smp in samples {
                if smp.t < now - hist_secs - 1e-9 {
                    continue;
                }
                let (pb, _) = frames.transform_state(frames.root, body_id, smp.pos_root, smp.vel_root);
                if !pb.is_finite() {
                    continue;
                }
                let trel = smp.t - now;
                if let Some(lt) = last_t {
                    if trel <= lt {
                        continue;
                    }
                }
                history.push(json!({
                    "t_rel_s": trel,
                    "position_eci_m": pb.to_array(),
                }));
                last_t = Some(trel);
            }
        }
        // Ensure the instantaneous state terminates history at t_rel = 0.
        if last_t.map(|lt| lt < -1e-9).unwrap_or(true) {
            history.push(json!({"t_rel_s": 0.0, "position_eci_m": r0.to_array()}));
        } else if let Some(last) = history.last_mut() {
            last["t_rel_s"] = json!(0.0);
            last["position_eci_m"] = json!(r0.to_array());
        }
        // Sparse sample cap to keep planet-view payloads bounded while preserving both ends.
        if history.len() > 3000 {
            let stride = (history.len() / 1500).max(1);
            let mut sampled: Vec<Value> = history.iter().step_by(stride).cloned().collect();
            if let Some(last) = history.last() {
                if sampled.last().map(|v| v.get("t_rel_s") != last.get("t_rel_s")).unwrap_or(true) {
                    sampled.push(last.clone());
                }
            }
            history = sampled;
        }

        // ---- Two-body prediction (RK4) ----
        let mut predicted: Vec<Value> = Vec::new();
        predicted.push(json!({
            "t_rel_s": 0.0,
            "position_eci_m": r0.to_array(),
            "velocity_eci_m_s": v0.to_array(),
            "altitude_m": altitude,
        }));
        let radial_dot_v = r0.dot(v0);
        let start_on_ground = altitude <= 1.0 && radial_dot_v <= 0.0;
        if !start_on_ground {
            let bound_orbit = ecc < 1.0 && a.is_finite() && a > 0.0 && peri_alt.unwrap_or(-1.0) > 0.0;
            let target_t = if bound_orbit {
                period.min(100_000.0)
            } else if energy < 0.0 && a.is_finite() && a > 0.0 {
                period.min(100_000.0)
            } else {
                60_000.0
            };
            let target_t = if target_t.is_finite() && target_t > 0.0 { target_t } else { 60_000.0 };
            let dt_nom = if period.is_finite() && period > 0.0 {
                (period / 2000.0).clamp(0.2, 20.0)
            } else {
                0.5
            };
            let accel = |r: Vec3| -> Vec3 {
                let rm = r.norm();
                if rm <= 1e-6 { Vec3::ZERO } else { r * (-mu / (rm * rm * rm)) }
            };
            let mut r = r0;
            let mut v = v0;
            let mut t = 0.0_f64;
            let mut raw: Vec<(f64, Vec3, Vec3, f64)> = Vec::new();
            let max_steps = 120_000usize;
            for _ in 0..max_steps {
                if t >= target_t {
                    break;
                }
                let h = dt_nom.min(target_t - t).max(1e-4);
                let k1r = v;
                let k1v = accel(r);
                let k2r = v + k1v * (h * 0.5);
                let k2v = accel(r + k1r * (h * 0.5));
                let k3r = v + k2v * (h * 0.5);
                let k3v = accel(r + k2r * (h * 0.5));
                let k4r = v + k3v * h;
                let k4v = accel(r + k3r * h);
                let r_new = r + (k1r + k2r * 2.0 + k3r * 2.0 + k4r) * (h / 6.0);
                let v_new = v + (k1v + k2v * 2.0 + k3v * 2.0 + k4v) * (h / 6.0);
                if !r_new.is_finite() || !v_new.is_finite() || r_new.norm() <= 1e-6 {
                    break;
                }
                t += h;
                r = r_new;
                v = v_new;
                let alt = r.norm() - radius;
                raw.push((t, r, v, alt));
                if alt <= 0.0 && r.dot(v) < 0.0 && (t > 0.5 || altitude > 1.0) {
                    // Clamp final predicted point onto the surface along the radial.
                    let rn = r.norm();
                    if rn > 1e-6 {
                        let r_surf = r * (radius / rn);
                        if let Some(last) = raw.last_mut() {
                            last.1 = r_surf;
                            last.3 = 0.0;
                        }
                    }
                    break;
                }
            }
            if !raw.is_empty() {
                let stride = (raw.len() / 240).max(1);
                for (idx, (tt, rr, vv, alt)) in raw.iter().enumerate() {
                    if idx % stride != 0 && idx + 1 != raw.len() {
                        continue;
                    }
                    predicted.push(json!({
                        "t_rel_s": tt,
                        "position_eci_m": rr.to_array(),
                        "velocity_eci_m_s": vv.to_array(),
                        "altitude_m": alt,
                    }));
                }
            }
        }

        Ok(json!({
            "entity": entity,
            "body": body_name,
            "earth_radius_m": radius,
            "mu_m3_s2": mu,
            "frame": "eci",
            "position_eci_m": r0.to_array(),
            "velocity_eci_m_s": v0.to_array(),
            "altitude_m": altitude,
            "speed_m_s": speed,
            "apoapsis_altitude_m": apo_alt,
            "periapsis_altitude_m": peri_alt,
            "eccentricity": ecc,
            "semi_major_axis_m": if a.is_finite() { json!(a) } else { Value::Null },
            "period_s": if period.is_finite() { json!(period) } else { Value::Null },
            "history_sample_interval_s": self.world.trajectory_sample_interval_s,
            "history": history,
            "predicted": predicted,
        }))
    }

    pub fn craft_analysis(&self, entity: EntityId) -> Result<Value, String> {
        let e = self
            .world
            .state
            .get(entity)
            .ok_or_else(|| format!("entity {entity} does not exist"))?;
        if e.kind != "vessel" {
            return Err(format!(
                "entity {entity} is not a vessel (kind '{}')",
                e.kind
            ));
        }
        let g0 = STANDARD_GRAVITY;
        let sea_pa = self.world.sea_level_pressure_pa();
        let parts_all: &[crate::builder::AssemblyPart] = if !e.craft_parts.is_empty() {
            &e.craft_parts
        } else {
            match &e.assembly {
                Some(a) => &a.parts,
                None => &[],
            }
        };
        let primary_uid = e
            .primary_uid
            .or_else(|| {
                parts_all
                    .iter()
                    .find(|p| p.def == "ctrl_uncrewed")
                    .or_else(|| parts_all.iter().find(|p| p.kind == "controller" || p.kind == "command"))
                    .or_else(|| parts_all.iter().find(|p| p.parent_uid.is_none()))
                    .map(|p| p.uid)
            })
            .unwrap_or(0);
        let (assembly_id_map, assembly_groups_list) = assembly_groups(parts_all, primary_uid);
        let part_count = if let Some((_, members)) = assembly_groups_list.iter().find(|(id, _)| *id == 0) {
            members.len()
        } else if let Some(a) = &e.assembly {
            a.parts.len()
        } else {
            1
        };
        let dry_mass = e
            .assembly
            .as_ref()
            .map(|a| a.dry_mass)
            .unwrap_or(e.body.dry_mass);

        // Engine list from assembly parts (uid order) with legacy single-engine fallback.
        let mut engines: Vec<(u32, crate::domain::propulsion::EngineSpec)> = Vec::new();
        if let Some(asm) = &e.assembly {
            for p in &asm.parts {
                if let Some(spec) = &p.engine {
                    engines.push((p.uid, spec.clone()));
                }
            }
        }
        if engines.is_empty() {
            if let Some(spec) = &e.engine {
                engines.push((0, spec.clone()));
            }
        }

        // Per-part mass / propellant budget (v4 craft-local geometry + v3 legacy aliases).
        let mut parts_json: Vec<Value> = Vec::new();
        let mut validation_warnings: Vec<Value> = Vec::new();
        let mut com_local_m = [0.0_f64; 3];
        let mut inertia_local = crate::math::Mat3::ZERO;
        let mut assemblies_json: Vec<Value> = Vec::new();
        if let Some(asm) = &e.assembly {
            // Primary assembly root (used for top-level com_local_m, which stays primary-only).
            let root_pos_primary = asm
                .parts
                .iter()
                .find(|p| p.uid == primary_uid)
                .or_else(|| asm.parts.iter().find(|p| p.parent_uid.is_none()))
                .or_else(|| asm.parts.iter().find(|p| p.kind == "controller"))
                .map(|p| p.pos_local)
                .unwrap_or(Vec3::ZERO);
            // For multi-assembly craft, all parts are expressed in the full graph COM frame;
            // convert using the primary root's position in that same frame, then craft_origin.
            let full_root_pos_legacy = parts_all
                .iter()
                .find(|p| p.uid == primary_uid)
                .or_else(|| parts_all.iter().find(|p| p.parent_uid.is_none()))
                .map(|p| p.pos_local)
                .unwrap_or(Vec3::ZERO);
            let craft_origin = asm.craft_origin_legacy;
            com_local_m = crate::v4::legacy_to_v4(-root_pos_primary + craft_origin).to_array();
            inertia_local = crate::v4::inertia_legacy_to_v4(&asm.inertia);
            let to_craft = |p_com_rel: Vec3| -> Vec3 {
                crate::v4::legacy_to_v4(p_com_rel - full_root_pos_legacy + craft_origin)
            };
            let mut children_by_parent: BTreeMap<u32, Vec<u32>> = BTreeMap::new();
            for p in parts_all {
                if let Some(parent) = p.parent_uid {
                    children_by_parent.entry(parent).or_default().push(p.uid);
                }
            }
            // U5 machine-readable node occupancy derived from the exact same connection endpoints
            // as `connections`: parent's node (`parent_node`) and child's node (`attachment_node`).
            let mut node_occ: BTreeMap<u32, (bool, bool)> = BTreeMap::new();
            for p in parts_all {
                if let Some(pu) = p.parent_uid {
                    match p.attachment_node.as_deref() {
                        Some("top") => node_occ.entry(p.uid).or_default().0 = true,
                        Some("bottom") => node_occ.entry(p.uid).or_default().1 = true,
                        _ => {}
                    }
                    match p.parent_node.as_deref() {
                        Some("top") => node_occ.entry(pu).or_default().0 = true,
                        Some("bottom") => node_occ.entry(pu).or_default().1 = true,
                        _ => {}
                    }
                }
            }
            for p in parts_all {
                let mut prop_mass = 0.0;
                let mut prop_cap = 0.0;
                for r in p.resources.values() {
                    if r.density > 0.0 {
                        prop_mass += r.amount.max(0.0) * r.density;
                        prop_cap += r.capacity.max(0.0) * r.density;
                    }
                }
                let children = children_by_parent.get(&p.uid).cloned().unwrap_or_default();
                let (top_occ, bottom_occ) = node_occ.get(&p.uid).copied().unwrap_or((false, false));
                let pos_craft = to_craft(p.pos_local);
                let com_rel_craft = crate::v4::legacy_to_v4(p.pos_local);
                let assembly_id = assembly_id_map.get(&p.uid).copied().unwrap_or(0);
                let mut part_json = json!({
                    "uid": p.uid,
                    "def": p.def,
                    "name": p.name,
                    "category": p.category,
                    "kind": p.kind,
                    "mvp_visible": p.mvp_visible,
                    "assembly_id": assembly_id,
                    "position_m": p.pos_local.to_array(),
                    "com_relative_local_m": com_rel_craft.to_array(),
                    "position_local_m": pos_craft.to_array(),
                    "r_bottom_m": p.r_bottom_m,
                    "r_top_m": p.r_top_m,
                    "height_m": p.height_m,
                    "color": p.color,
                    "hp": p.hp,
                    "max_hp": p.max_hp,
                    "destroyed": p.destroyed,
                    "alive": !p.destroyed && p.hp > 0.0,
                    "attach_parent": p.parent_uid,
                    "attach_node": p.parent_node,
                    "attach_self_node": p.attachment_node,
                    "attach_children": children,
                    "node_occupancy": {
                        "top": if top_occ { "occupied" } else { "free" },
                        "bottom": if bottom_occ { "occupied" } else { "free" },
                    },
                    "geometry_locks": {
                        "top": top_occ,
                        "bottom": bottom_occ,
                        "height": top_occ && bottom_occ,
                    },
                    "geometry_editability": {
                        "r_top": true,
                        "r_bottom": true,
                        "extend_top": !top_occ,
                        "extend_bottom": !bottom_occ,
                        "height": !(top_occ && bottom_occ),
                        "mean_diameter": true,
                    },
                    "dry_mass_kg": p.dry_mass,
                    "propellant_mass_kg": prop_mass,
                    "propellant_capacity_kg": prop_cap,
                    "wet_mass_kg": p.dry_mass + prop_mass,
                });
                if let Some(g) = &p.engine_geometry {
                    if let Some(obj) = part_json.as_object_mut() {
                        obj.insert("engine_geometry".into(), serde_json::to_value(g).unwrap_or(Value::Null));
                    }
                }
                parts_json.push(part_json);
            }
            // Non-blocking interface radius mismatch warnings on axial stack connections.
            for p in parts_all {
                let Some(pu) = p.parent_uid else { continue };
                let Some(par) = parts_all.iter().find(|x| x.uid == pu) else { continue };
                let p_node = p.parent_node.as_deref().unwrap_or("bottom");
                let c_node = p.attachment_node.as_deref().unwrap_or("top");
                let parent_r = match p_node {
                    "bottom" => Some(par.r_bottom_m),
                    "top" => Some(par.r_top_m),
                    _ => None,
                };
                let child_r = match c_node {
                    "bottom" => Some(p.r_bottom_m),
                    "top" => Some(p.r_top_m),
                    _ => None,
                };
                if let (Some(rp), Some(rc)) = (parent_r, child_r) {
                    if rp > 0.0 && rc > 0.0 && (rp - rc).abs() > 0.02 {
                        validation_warnings.push(json!({
                            "code": "interface_radius_mismatch",
                            "severity": "warning",
                            "message": format!("连接面半径不同：uid {} {} {:.3} m / uid {} {} {:.3} m，相差 {:.3} m；请匹配两端半径或开启 auto_resize=true", par.uid, p_node, rp, p.uid, c_node, rc, (rp - rc).abs()),
                            "parent_uid": par.uid,
                            "child_uid": p.uid,
                            "parent_node": p_node,
                            "child_node": c_node,
                            "parent_radius_m": rp,
                            "child_radius_m": rc,
                            "diff_m": (rp - rc).abs(),
                        }));
                    }
                }
            }
            // v5 assemblies summary: each connected component with current wet mass and craft-local COM.
            for (aid, members) in &assembly_groups_list {
                let mut part_uids = members.clone();
                part_uids.sort_unstable();
                let mut mass = 0.0;
                let mut dry = 0.0;
                let mut weighted = Vec3::ZERO;
                let mut has_controller = false;
                for uid in &part_uids {
                    if let Some(p) = parts_all.iter().find(|x| x.uid == *uid) {
                        let pm = crate::builder::current_part_mass(p);
                        mass += pm;
                        dry += if p.destroyed { 0.0 } else { p.dry_mass };
                        weighted += to_craft(p.pos_local) * pm;
                        if p.def == "ctrl_uncrewed" || p.kind == "controller" || p.kind == "command" || p.category == "command" {
                            has_controller = true;
                        }
                    }
                }
                let com = if mass > 0.0 { weighted / mass } else { Vec3::ZERO };
                let primary = *aid == 0;
                assemblies_json.push(json!({
                    "id": aid,
                    "part_uids": part_uids,
                    "part_count": part_uids.len(),
                    "primary": primary,
                    "has_controller": has_controller,
                    "controllable": primary && has_controller,
                    "mass_kg": mass,
                    "dry_mass_kg": dry,
                    "com_local_m": com.to_array(),
                }));
            }
        } else {
            let mut prop_mass = 0.0;
            let mut prop_cap = 0.0;
            for r in e.resources.values() {
                if r.density > 0.0 {
                    prop_mass += r.amount.max(0.0) * r.density;
                    prop_cap += r.capacity.max(0.0) * r.density;
                }
            }
            parts_json.push(json!({
                "uid": 0,
                "def": e.name,
                "dry_mass_kg": e.body.dry_mass,
                "propellant_mass_kg": prop_mass,
                "propellant_capacity_kg": prop_cap,
                "wet_mass_kg": e.body.dry_mass + prop_mass,
            }));
            assemblies_json.push(json!({
                "id": 0,
                "part_uids": [0],
                "part_count": 1,
                "primary": true,
                "has_controller": true,
                "controllable": true,
                "mass_kg": e.body.mass,
                "dry_mass_kg": e.body.dry_mass,
                "com_local_m": [0.0, 0.0, 0.0],
            }));
        }

        let mut prop_keys: BTreeSet<String> = BTreeSet::new();
        for (_, eng) in &engines {
            prop_keys.insert(eng.propellant.clone());
        }
        if prop_keys.is_empty() {
            for (k, r) in &e.resources {
                if r.density > 0.0 {
                    prop_keys.insert(k.clone());
                }
            }
        }
        let mut propellant_kg = 0.0;
        let mut propellant_capacity_kg = 0.0;
        for key in &prop_keys {
            if let Some(r) = e.resources.get(key) {
                propellant_kg += r.amount.max(0.0) * r.density;
                propellant_capacity_kg += r.capacity.max(0.0) * r.density;
            }
        }
        let wet_mass_kg = dry_mass + propellant_kg;

        let mut total_thrust_vac_n = 0.0;
        let mut total_thrust_sl_n = 0.0;
        let mut mdot_full_sum = 0.0;
        for (_, spec) in &engines {
            let vac = full_throttle_vacuum_point(spec, g0);
            let sl = operating_point(spec, 1.0, sea_pa, g0);
            total_thrust_vac_n += vac.thrust_n.max(0.0);
            total_thrust_sl_n += sl.thrust_n.max(0.0);
            mdot_full_sum += vac.mass_flow_kg_s.max(0.0);
        }
        let isp_vac_s = if mdot_full_sum > 0.0 {
            total_thrust_vac_n / (mdot_full_sum * g0)
        } else {
            engines
                .first()
                .map(|(_, s)| s.isp_vac)
                .unwrap_or(0.0)
        };
        let isp_sl_s = if mdot_full_sum > 0.0 {
            total_thrust_sl_n / (mdot_full_sum * g0)
        } else {
            0.0
        };
        let engine_count = engines.len() as u32;
        let twr_sea_level = if wet_mass_kg > 0.0 {
            total_thrust_sl_n / (wet_mass_kg * g0)
        } else {
            0.0
        };
        let delta_v_vac_m_s = if dry_mass > 0.0
            && wet_mass_kg >= dry_mass
            && wet_mass_kg > 0.0
            && isp_vac_s > 0.0
        {
            isp_vac_s * g0 * (wet_mass_kg / dry_mass).ln()
        } else {
            0.0
        };

        let stage_json = |index: u32,
                          name: &str,
                          stage_part_count: usize,
                          specs: &[&crate::domain::propulsion::EngineSpec],
                          prop: f64,
                          stage_dry: f64|
         -> Value {
            let stage_wet = stage_dry + prop;
            let mut s_vac = 0.0;
            let mut s_sl = 0.0;
            let mut s_mdot = 0.0;
            let mut s_count = 0u32;
            if prop > 0.0 {
                for spec in specs {
                    let vac = full_throttle_vacuum_point(spec, g0);
                    let sl = operating_point(spec, 1.0, sea_pa, g0);
                    s_vac += vac.thrust_n.max(0.0);
                    s_sl += sl.thrust_n.max(0.0);
                    s_mdot += vac.mass_flow_kg_s.max(0.0);
                    s_count += 1;
                }
            }
            let s_isp_vac = if s_mdot > 0.0 {
                s_vac / (s_mdot * g0)
            } else {
                0.0
            };
            let s_isp_sl = if s_mdot > 0.0 {
                s_sl / (s_mdot * g0)
            } else {
                0.0
            };
            let s_twr = if stage_wet > 0.0 {
                s_sl / (stage_wet * g0)
            } else {
                0.0
            };
            let s_burn = if s_mdot > 0.0 {
                prop / s_mdot
            } else {
                0.0
            };
            let s_dv = if prop > 0.0
                && stage_dry > 0.0
                && stage_wet > stage_dry
                && s_isp_vac > 0.0
            {
                s_isp_vac * g0 * (stage_wet / stage_dry).ln()
            } else {
                0.0
            };
            json!({
                "index": index,
                "name": name,
                "part_count": stage_part_count,
                "wet_mass_kg": stage_wet,
                "dry_mass_kg": stage_dry,
                "propellant_kg": prop,
                "engine_count": s_count,
                "thrust_sl_n": s_sl,
                "thrust_vac_n": s_vac,
                "isp_sl_s": s_isp_sl,
                "isp_vac_s": s_isp_vac,
                "twr_sl": s_twr,
                "burn_time_s": s_burn,
                "delta_v_vac_m_s": s_dv,
            })
        };

        let mut stages_json: Vec<Value> = Vec::new();
        if let Some(plan) = &e.stage_plan {
            if plan.is_empty() {
                if engine_count > 0 {
                    let specs: Vec<&crate::domain::propulsion::EngineSpec> =
                        engines.iter().map(|(_, s)| s).collect();
                    stages_json.push(stage_json(
                        0,
                        "默认级",
                        part_count,
                        &specs,
                        propellant_kg,
                        dry_mass,
                    ));
                }
            } else {
                let first_ignite = plan.iter().position(|st| {
                    st.actions.iter().any(|a| {
                        a.action_type == "ignite_engines"
                            && a.parts
                                .iter()
                                .any(|uid| engines.iter().any(|(eu, _)| eu == uid))
                    })
                });
                for (pos, st) in plan.iter().enumerate() {
                    let mut action_uids: BTreeSet<u32> = BTreeSet::new();
                    let mut ignite_uids: BTreeSet<u32> = BTreeSet::new();
                    for a in &st.actions {
                        for uid in &a.parts {
                            action_uids.insert(*uid);
                            if a.action_type == "ignite_engines" {
                                ignite_uids.insert(*uid);
                            }
                        }
                    }
                    let is_first = first_ignite == Some(pos);
                    let prop = if is_first {
                        propellant_kg
                    } else {
                        0.0
                    };
                    let specs: Vec<&crate::domain::propulsion::EngineSpec> = if is_first {
                        engines
                            .iter()
                            .filter(|(uid, _)| ignite_uids.contains(uid))
                            .map(|(_, s)| s)
                            .collect()
                    } else {
                        Vec::new()
                    };
                    let name = if st.name.trim().is_empty() {
                        format!("Stage {}", st.index)
                    } else {
                        st.name.clone()
                    };
                    stages_json.push(stage_json(
                        st.index,
                        &name,
                        action_uids.len(),
                        &specs,
                        prop,
                        dry_mass,
                    ));
                }
            }
        } else if engine_count > 0 || propellant_capacity_kg > 0.0 {
            let specs: Vec<&crate::domain::propulsion::EngineSpec> =
                engines.iter().map(|(_, s)| s).collect();
            stages_json.push(stage_json(
                0,
                "默认级",
                part_count,
                &specs,
                propellant_kg,
                dry_mass,
            ));
        }

        Ok(json!({
            "entity": entity,
            "coordinate_system": "craft_local",
            "primary_uid": primary_uid,
            "assemblies": assemblies_json,
            "part_count": part_count,
            "total_mass_kg": e.body.mass,
            "com_local_m": com_local_m,
            "inertia_local_kg_m2": inertia_local.m,
            "validation": {
                "warnings": validation_warnings,
            },
            "wet_mass_kg": wet_mass_kg,
            "dry_mass_kg": dry_mass,
            "propellant_kg": propellant_kg,
            "propellant_capacity_kg": propellant_capacity_kg,
            "engine_count": engine_count,
            "total_thrust_vac_n": total_thrust_vac_n,
            "total_thrust_sl_n": total_thrust_sl_n,
            "isp_vac_s": isp_vac_s,
            "isp_sl_s": isp_sl_s,
            "twr_sea_level": twr_sea_level,
            "delta_v_vac_m_s": delta_v_vac_m_s,
            "parts": parts_json,
            "stages": stages_json,
            "environment": {
                "body": self.world.environment_body_name(e),
                "surface_gravity_m_s2": self.world.environment_surface_gravity(e),
                "sea_level_pressure_pa": sea_pa,
            },
            "launch_site": {
                "ground_altitude_m": 0.0,
                "pad_top_altitude_m": 0.0,
                "earth_radius_m": self
                    .world
                    .frames
                    .central_body(e.frame)
                    .and_then(|cid| self.world.frames.get(cid).ok().map(|n| n.radius))
                    .unwrap_or(6_371_000.0),
            },
        }))
    }

    pub fn audit_entries(&self) -> &[crate::command::AuditEntry] {
        &self.audit.entries
    }
}

/// v5: connected components of a part list (undirected parent links), with stable assembly ids:
/// the component containing `primary_uid` is id 0; other components sorted by minimum part uid.
fn assembly_groups(
    parts: &[crate::builder::AssemblyPart],
    primary_uid: u32,
) -> (BTreeMap<u32, u32>, Vec<(u32, Vec<u32>)>) {
    let mut adj: BTreeMap<u32, Vec<u32>> = BTreeMap::new();
    for p in parts {
        adj.entry(p.uid).or_default();
    }
    for p in parts {
        if let Some(pu) = p.parent_uid {
            if adj.contains_key(&pu) {
                adj.entry(p.uid).or_default().push(pu);
                adj.entry(pu).or_default().push(p.uid);
            }
        }
    }
    let mut visited: BTreeSet<u32> = BTreeSet::new();
    let mut comps: Vec<Vec<u32>> = Vec::new();
    for p in parts {
        if visited.contains(&p.uid) { continue; }
        let mut stack = vec![p.uid];
        visited.insert(p.uid);
        let mut members = Vec::new();
        while let Some(cur) = stack.pop() {
            members.push(cur);
            if let Some(ns) = adj.get(&cur) {
                for &n in ns {
                    if visited.insert(n) {
                        stack.push(n);
                    }
                }
            }
        }
        members.sort_unstable();
        comps.push(members);
    }
    let primary_comp: Vec<u32> = comps
        .iter()
        .find(|c| c.contains(&primary_uid))
        .or_else(|| comps.first())
        .cloned()
        .unwrap_or_default();
    let mut others: Vec<Vec<u32>> = comps
        .into_iter()
        .filter(|c| *c != primary_comp)
        .collect();
    others.sort_by_key(|c| c.first().copied().unwrap_or(u32::MAX));
    let mut groups: Vec<Vec<u32>> = Vec::new();
    if !primary_comp.is_empty() {
        groups.push(primary_comp);
    }
    groups.extend(others);
    let mut map = BTreeMap::new();
    let mut out = Vec::new();
    for (idx, members) in groups.into_iter().enumerate() {
        let id = idx as u32;
        for &uid in &members {
            map.insert(uid, id);
        }
        out.push((id, members));
    }
    (map, out)
}

fn free_min_altitude_with_cfg(
    frames: &crate::frames::FrameGraph,
    cfg: Option<&GroundConfig>,
    f: &crate::state::FreeAssemblyRuntime,
) -> Option<f64> {
    let cid = frames.central_body(f.frame)?;
    let body = frames.get(cid).ok()?;
    let r_surf = match cfg {
        Some(c) if c.surface_radius > 0.0 => c.surface_radius,
        _ => body.radius,
    };
    if r_surf <= 0.0 {
        return None;
    }
    Some(free_min_altitude_at(f, f.position_frame_m, r_surf))
}

fn free_min_altitude_at(
    f: &crate::state::FreeAssemblyRuntime,
    p: Vec3,
    surface_radius: f64,
) -> f64 {
    if f.collision_offsets_craft_m.is_empty() {
        return p.norm() - surface_radius;
    }
    let mut min_alt = f64::INFINITY;
    for off in &f.collision_offsets_craft_m {
        let world_off = f.orientation_legacy.rotate_vec(crate::v4::v4_to_legacy(*off));
        let d = (p + world_off).norm() - surface_radius;
        if d < min_alt {
            min_alt = d;
        }
    }
    if min_alt.is_finite() { min_alt } else { p.norm() - surface_radius }
}