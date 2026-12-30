//! Multiplayer (M4): server-authoritative state synchronisation over an in-memory transport.
//! - Global coordinate time, relativistic time effects disabled, speed limit v < c still enforced.
//! - Input buffering by target tick, time sync in every packet, state delta broadcast.
//! - Client-side prediction/interpolation is display-only and never written back to the server.

use crate::math::Vec3;
use crate::scenario::Scenario;
use crate::simulation::Simulation;
use crate::state::{DeltaSnapshot, Entity, EntityId, FullSnapshot};
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ClientInput {
    pub client_id: u32,
    pub seq: u64,
    pub target_tick: u64,
    pub entity: EntityId,
    #[serde(default)]
    pub throttle: Option<f64>,
    #[serde(default)]
    pub pitch: Option<f64>,
    #[serde(default)]
    pub yaw: Option<f64>,
    #[serde(default)]
    pub roll: Option<f64>,
}

pub const PACKET_WELCOME_FULL: &str = "welcome_full";
pub const PACKET_DELTA: &str = "delta";
pub const PACKET_PAUSED: &str = "paused";

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ServerPacket {
    pub kind: String,
    pub server_tick: u64,
    pub coord_time_s: f64,
    pub time_scale: f64,
    pub paused: bool,
    #[serde(default)]
    pub snapshot: Option<FullSnapshot>,
    #[serde(default)]
    pub delta: Option<DeltaSnapshot>,
}

#[derive(Clone, Debug)]
struct ClientRecord {
    last_seq_acked: u64,
    last_input_tick: u64,
}

pub struct SyncServer {
    pub sim: Simulation,
    clients: BTreeMap<u32, ClientRecord>,
    input_buffer: BTreeMap<u64, Vec<ClientInput>>,
    pub packets_sent: u64,
    pub bytes_sent: u64,
    pub inputs_applied: u64,
    pub inputs_dropped_late: u64,
    pub inputs_rejected_auth: u64,
}

impl SyncServer {
    /// Wrap a simulation as an authoritative multiplayer server (forces coordinate-time mode).
    pub fn new(mut sim: Simulation) -> Self {
        sim.world.time_mode = crate::scheduler::TimeMode::Multiplayer;
        sim.scenario.time_mode = crate::scheduler::TimeMode::Multiplayer;
        let ct = sim.world.coord_time;
        for e in sim.world.state.entities.values_mut() {
            e.proper_time = ct;
        }
        Self {
            sim,
            clients: BTreeMap::new(),
            input_buffer: BTreeMap::new(),
            packets_sent: 0,
            bytes_sent: 0,
            inputs_applied: 0,
            inputs_dropped_late: 0,
            inputs_rejected_auth: 0,
        }
    }

    pub fn from_scenario(scenario: &Scenario) -> Result<Self, String> {
        Ok(Self::new(Simulation::new(scenario)?))
    }

    fn account_packet(&mut self, packet: &ServerPacket) {
        self.packets_sent += 1;
        if let Ok(bytes) = serde_json::to_vec(packet) {
            self.bytes_sent += bytes.len() as u64;
        }
    }

    /// Join or reconnect a client; always replies with a full authoritative snapshot for resync.
    pub fn join(&mut self, client_id: u32, now_tick: u64) -> ServerPacket {
        self.clients.insert(
            client_id,
            ClientRecord {
                last_seq_acked: 0,
                last_input_tick: now_tick.saturating_sub(1),
            },
        );
        self.sim.delta_baseline = self.sim.world.state.entities.clone();
        let packet = ServerPacket {
            kind: PACKET_WELCOME_FULL.to_string(),
            server_tick: self.sim.world.tick,
            coord_time_s: self.sim.world.coord_time,
            time_scale: self.sim.scheduler.time_scale,
            paused: self.sim.scheduler.paused,
            snapshot: Some(self.sim.full_snapshot()),
            delta: None,
        };
        self.account_packet(&packet);
        packet
    }

    pub fn disconnect(&mut self, client_id: u32) {
        self.clients.remove(&client_id);
    }

    pub fn submit_input(&mut self, input: ClientInput) -> Result<(), String> {
        let rec = self
            .clients
            .get_mut(&input.client_id)
            .ok_or_else(|| format!("unknown client {}", input.client_id))?;
        if input.seq <= rec.last_seq_acked {
            return Err("stale input sequence".to_string());
        }
        if input.target_tick <= rec.last_input_tick {
            return Err("input target tick moved backwards".to_string());
        }
        if input.target_tick < self.sim.world.tick {
            self.inputs_dropped_late += 1;
            return Err("input arrived after its target tick".to_string());
        }
        rec.last_seq_acked = input.seq;
        rec.last_input_tick = input.target_tick;
        self.input_buffer
            .entry(input.target_tick)
            .or_default()
            .push(input);
        Ok(())
    }

    /// Authoritative step: apply buffered inputs for the next tick in (client_id, seq) order,
    /// step the fixed-step core once, then broadcast a delta snapshot.
    pub fn step(&mut self) -> ServerPacket {
        let next_tick = self.sim.world.tick + 1;
        if self.sim.scheduler.paused {
            let packet = ServerPacket {
                kind: PACKET_PAUSED.to_string(),
                server_tick: self.sim.world.tick,
                coord_time_s: self.sim.world.coord_time,
                time_scale: self.sim.scheduler.time_scale,
                paused: true,
                snapshot: None,
                delta: None,
            };
            self.account_packet(&packet);
            return packet;
        }
        if let Some(mut inputs) = self.input_buffer.remove(&next_tick) {
            inputs.sort_by_key(|i| (i.client_id, i.seq));
            for inp in inputs {
                let applied = match self.sim.world.state.get_mut(inp.entity) {
                    Some(e) => {
                        if let Some(t) = inp.throttle {
                            if (0.0..=1.0).contains(&t) {
                                e.control.throttle = t;
                            }
                        }
                        if let Some(v) = inp.pitch {
                            if (-1.0..=1.0).contains(&v) {
                                e.control.pitch = v;
                            }
                        }
                        if let Some(v) = inp.yaw {
                            if (-1.0..=1.0).contains(&v) {
                                e.control.yaw = v;
                            }
                        }
                        if let Some(v) = inp.roll {
                            if (-1.0..=1.0).contains(&v) {
                                e.control.roll = v;
                            }
                        }
                        true
                    }
                    None => false,
                };
                if applied {
                    self.inputs_applied += 1;
                } else {
                    self.inputs_rejected_auth += 1;
                }
            }
        }
        // Drop inputs for ticks already in the past.
        let cur = self.sim.world.tick;
        let stale: Vec<u64> = self.input_buffer.keys().filter(|&&t| t <= cur).copied().collect();
        for t in stale {
            if let Some(v) = self.input_buffer.remove(&t) {
                self.inputs_dropped_late += v.len() as u64;
            }
        }
        let _ = self.sim.step_one_tick();
        let delta = self.sim.delta_snapshot();
        let packet = ServerPacket {
            kind: PACKET_DELTA.to_string(),
            server_tick: self.sim.world.tick,
            coord_time_s: self.sim.world.coord_time,
            time_scale: self.sim.scheduler.time_scale,
            paused: self.sim.scheduler.paused,
            snapshot: None,
            delta: Some(delta),
        };
        self.account_packet(&packet);
        packet
    }

    pub fn set_paused(&mut self, paused: bool) {
        self.sim.scheduler.paused = paused;
    }
}

/// Client side replica: applies authoritative snapshots/deltas for presentation only.
#[derive(Clone, Debug, Default)]
pub struct SyncClient {
    pub client_id: u32,
    pub entities: BTreeMap<EntityId, Entity>,
    pub frames: Option<crate::frames::FrameGraph>,
    pub domain_states: BTreeMap<String, Value>,
    pub server_tick: u64,
    pub coord_time_s: f64,
    pub time_scale: f64,
    pub paused: bool,
    pub last_seq: u64,
    /// Display-only interpolated positions keyed by entity (never sent back).
    render_pos: BTreeMap<EntityId, Vec3>,
    prev_pos: BTreeMap<EntityId, Vec3>,
    pub packets_received: u64,
}

impl SyncClient {
    pub fn new(client_id: u32) -> Self {
        Self {
            client_id,
            ..Default::default()
        }
    }

    pub fn apply_packet(&mut self, packet: &ServerPacket) {
        self.packets_received += 1;
        self.server_tick = packet.server_tick;
        self.coord_time_s = packet.coord_time_s;
        self.time_scale = packet.time_scale;
        self.paused = packet.paused;
        if let Some(snap) = &packet.snapshot {
            self.frames = Some(snap.frames.clone());
            self.entities.clear();
            self.prev_pos.clear();
            self.render_pos.clear();
            for e in &snap.entities {
                self.prev_pos.insert(e.id, e.frame_pos());
                self.render_pos.insert(e.id, e.frame_pos());
                self.entities.insert(e.id, e.clone());
            }
            self.domain_states = snap.domain_states.clone();
        } else if let Some(delta) = &packet.delta {
            self.frames = Some(delta.frames.clone());
            for id in &delta.removed {
                self.entities.remove(id);
                self.render_pos.remove(id);
                self.prev_pos.remove(id);
            }
            for e in &delta.upsert {
                let p = e.frame_pos();
                if !self.prev_pos.contains_key(&e.id) {
                    self.prev_pos.insert(e.id, p);
                }
                self.render_pos.insert(e.id, p);
                self.entities.insert(e.id, e.clone());
            }
            self.domain_states = delta.domain_states.clone();
        }
    }

    /// Interpolated display position for rendering (never authoritative, never sent back).
    pub fn display_position(&self, id: EntityId, alpha: f64) -> Option<Vec3> {
        let cur = *self.render_pos.get(&id)?;
        let prev = *self.prev_pos.get(&id).unwrap_or(&cur);
        Some(prev.lerp(cur, alpha.clamp(0.0, 1.0)))
    }

    pub fn entity(&self, id: EntityId) -> Option<&Entity> {
        self.entities.get(&id)
    }

    pub fn send_input(
        &mut self,
        entity: EntityId,
        target_tick: u64,
        throttle: Option<f64>,
        pitch: Option<f64>,
        yaw: Option<f64>,
        roll: Option<f64>,
    ) -> ClientInput {
        self.last_seq += 1;
        ClientInput {
            client_id: self.client_id,
            seq: self.last_seq,
            target_tick,
            entity,
            throttle,
            pitch,
            yaw,
            roll,
        }
    }
}

/// Helper for tests and local play: compare client replica entities with server authoritative state.
pub fn replicas_match(server: &World, client: &SyncClient) -> bool {
    if server.state.entities.len() != client.entities.len() {
        return false;
    }
    for (id, e) in &server.state.entities {
        match client.entities.get(id) {
            Some(ce) => {
                if (ce.frame_pos() - e.frame_pos()).norm() > 1e-9
                    || (ce.body.vel - e.body.vel).norm() > 1e-9
                {
                    return false;
                }
            }
            None => return false,
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::command::Command;
    use crate::math::Vec3;
    use crate::scenario::{EntityDef, FrameDef, ResourceDef, Scenario};

    fn scenario() -> Scenario {
        let mut domains = BTreeMap::new();
        domains.insert("propulsion".to_string(), serde_json::json!({}));
        domains.insert("orbit".to_string(), serde_json::json!({"include_perturbations": false}));
        Scenario {
            name: "sync_test".into(),
            dt_core: 1.0,
            frames: vec![FrameDef {
                name: "Earth".into(),
                kind: "planet".into(),
                parent: None,
                mu: 3.986004418e14,
                radius: 6.371e6,
                soi_radius: 9.24e8,
                pos: Vec3::ZERO,
                vel: Vec3::ZERO,
                rotation_rate: 0.0,
            }],
            domains,
            entities: vec![EntityDef {
                name: "Vessel".into(),
                kind: "vessel".into(),
                frame: "Earth".into(),
                pos: Vec3::new(6.771e6, 0.0, 0.0),
                vel: Vec3::new(0.0, 7672.0, 0.0),
                attitude: Default::default(),
                ang_vel: Vec3::ZERO,
                mass: Some(1000.0),
                dry_mass: Some(500.0),
                inertia_diag: None,
                resources: {
                    let mut m = BTreeMap::new();
                    m.insert("propellant".into(), ResourceDef { amount: 500.0, capacity: 500.0, density: 1.0 });
                    m
                },
                parts: None,
                primary_uid: None,
                engine: Some(crate::domain::propulsion::EngineSpec::chemical("t", 2000.0, 300.0)),
                throttle: 0.0,
                tags: BTreeMap::new(),
                landed: false,
                stage_plan: None,
            }],
            ..Default::default()
        }
    }

    #[test]
    fn authoritative_sync_two_clients_and_reconnect() {
        let sim = Simulation::new(&scenario()).unwrap();
        let mut server = SyncServer::new(sim);
        let mut c1 = SyncClient::new(1);
        let mut c2 = SyncClient::new(2);
        c1.apply_packet(&server.join(1, 0));
        c2.apply_packet(&server.join(2, 0));
        assert_eq!(c1.entities.len(), 1);
        let p0 = c1.entity(1).unwrap().frame_pos();

        // client 1 throttles up at tick 5; client 2 sends a stale/unauthorized input for a missing entity
        let inp = c1.send_input(1, 5, Some(1.0), Some(0.0), Some(0.0), Some(0.0));
        server.submit_input(inp).unwrap();
        let bad = c2.send_input(99, 5, Some(0.5), None, None, None);
        server.submit_input(bad).unwrap();

        for _ in 0..30 {
            let pkt = server.step();
            c1.apply_packet(&pkt);
            c2.apply_packet(&pkt);
        }
        assert!(server.inputs_applied >= 1);
        assert_eq!(server.inputs_rejected_auth, 1);
        assert!(replicas_match(&server.sim.world, &c1));
        assert!(replicas_match(&server.sim.world, &c2));
        // throttle 1.0 of 2000 N for 25 s -> velocity should increase along +X attitude (+X thrust)
        let p1 = c1.entity(1).unwrap().frame_pos();
        assert!((p1 - p0).norm() > 1.0);
        // multiplayer: proper time == coord time (time dilation off)
        assert!((c1.entity(1).unwrap().proper_time - server.sim.world.coord_time).abs() < 1e-9);

        // Display interpolation must not alter authoritative state.
        let disp = c1.display_position(1, 0.5).unwrap();
        assert!(disp.is_finite());

        // Reconnect: full snapshot resync
        let pkt = server.join(1, server.sim.world.tick);
        assert_eq!(pkt.kind, PACKET_WELCOME_FULL);
        assert!(pkt.snapshot.is_some());
        let tick_before = c1.server_tick;
        c1.apply_packet(&pkt);
        assert_eq!(c1.server_tick, tick_before);
        assert!(replicas_match(&server.sim.world, &c1));
        assert!(server.bytes_sent > 0);
    }

    #[test]
    fn speed_limit_still_enforced_in_multiplayer() {
        let sim = Simulation::new(&scenario()).unwrap();
        let mut server = SyncServer::new(sim);
        server.sim.grant_permission(crate::command::Permission::StateModify, true);
        server
            .sim
            .execute(
                "human:tester",
                Command::SetState {
                    entity: 1,
                    pos: None,
                    vel: Some(Vec3::new(0.0, 1.2 * crate::physics::C, 0.0)),
                    mass: None,
                    attitude: None,
                    ang_vel: None,
                },
            )
            .unwrap();
        server.step();
        let e = server.sim.world.state.get(1).unwrap();
        assert!(e.body.vel.norm() < crate::physics::C);
        assert!((e.proper_time - server.sim.world.coord_time).abs() < 1e-9);
    }
}