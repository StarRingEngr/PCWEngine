//! Simulation facade: ties World + domains + scheduler + recorder + command bus together.

use crate::builder::PartCatalog;
use crate::command::{AuditLog, Command, Permission, PermissionSet, Query};
use crate::derived::derived_for;
use crate::domain::atmosphere::AtmosphereConfig;
use crate::domain::flight_control;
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
        // New flight control is enabled per scenario: presence of the domain enables it for all
        // existing entities and gives each a local-ENU zenith default target.
        if domain_ids.iter().any(|d| d == "flight_control") {
            let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
            for id in ids {
                if let Some(mut e) = world.state.entities.remove(&id) {
                    flight_control::init_runtime(&world, &mut e);
                    world.state.entities.insert(id, e);
                }
            }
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
                        "stage_plan", "flight_control", "parachute_drag"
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
                let catalog = crate::builder::PartCatalog::builtin();
                let parts: Vec<&crate::builder::PartDef> = catalog.parts.values().collect();
                Ok(json!({
                    "catalog": "builtin",
                    "count": parts.len(),
                    "parts": parts,
                }))
            }
            Query::CraftAnalysis { entity } => self.craft_analysis(entity),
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
        let part_count = e.assembly.as_ref().map(|a| a.parts.len()).unwrap_or(1);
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

        // Per-part mass / propellant budget.
        let mut parts_json: Vec<Value> = Vec::new();
        if let Some(asm) = &e.assembly {
            let mut children_by_parent: BTreeMap<u32, Vec<u32>> = BTreeMap::new();
            for p in &asm.parts {
                if let Some(parent) = p.parent_uid {
                    children_by_parent.entry(parent).or_default().push(p.uid);
                }
            }
            for p in &asm.parts {
                let mut prop_mass = 0.0;
                let mut prop_cap = 0.0;
                for r in p.resources.values() {
                    if r.density > 0.0 {
                        prop_mass += r.amount.max(0.0) * r.density;
                        prop_cap += r.capacity.max(0.0) * r.density;
                    }
                }
                let children = children_by_parent.get(&p.uid).cloned().unwrap_or_default();
                parts_json.push(json!({
                    "uid": p.uid,
                    "def": p.def,
                    "name": p.name,
                    "category": p.category,
                    "position_m": p.pos_local.to_array(),
                    "attach_parent": p.parent_uid,
                    "attach_node": p.parent_node,
                    "attach_self_node": p.attachment_node,
                    "attach_children": children,
                    "dry_mass_kg": p.dry_mass,
                    "propellant_mass_kg": prop_mass,
                    "propellant_capacity_kg": prop_cap,
                    "wet_mass_kg": p.dry_mass + prop_mass,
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
            "part_count": part_count,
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
        }))
    }

    pub fn audit_entries(&self) -> &[crate::command::AuditEntry] {
        &self.audit.entries
    }
}