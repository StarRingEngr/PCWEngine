//! pcw-render-host — read-only render host placeholder (07_RenderHost.md).
//!
//! The real-time / debug / cinematic renderer is a separate, human-owned process. This crate is a
//! deliberately minimal, renderer-agnostic *consumer* skeleton so the data flow is exercised:
//! it only receives snapshots/events/time-mapping data from the core and never holds a
//! `Simulation`, never sends commands and never modifies core state.
//!
//! This is a placeholder: no GPU backend, no windowing, no camera script engine — the actual
//! visual output is tracked separately in 07_RenderHost.md / 11_Roadmap.md / 12_OpenItems.md.

use pcw_core::event::SimEvent;
use pcw_core::math::{Quat, Vec3};
use pcw_core::state::{DeltaSnapshot, EntityId, FullSnapshot, StateStore};
use serde::{Deserialize, Serialize};

/// Render-side quaternion interpolation (shortest-path normalized lerp; never touches core state).
fn slerp_quat(a: Quat, b: Quat, t: f64) -> Quat {
    let dot = a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z;
    let s = if dot < 0.0 { -1.0 } else { 1.0 };
    Quat {
        w: a.w * (1.0 - t) + s * b.w * t,
        x: a.x * (1.0 - t) + s * b.x * t,
        y: a.y * (1.0 - t) + s * b.y * t,
        z: a.z * (1.0 - t) + s * b.z * t,
    }
    .normalize()
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RenderMode {
    /// Interpolated real-time rendering; may drop frames, never feeds back into core stepping.
    Realtime,
    /// Overlay reference frames, events and causal chains.
    Debug,
    /// Offline rendering from recorded data (multi-camera, scripts, post-processing).
    Cinematic,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CameraState {
    pub position_m: Vec3,
    pub target_m: Vec3,
    pub up: Vec3,
    pub fov_deg: f64,
}

impl Default for CameraState {
    fn default() -> Self {
        Self {
            position_m: Vec3::new(0.0, 0.0, 20.0),
            target_m: Vec3::ZERO,
            up: Vec3::new(0.0, 1.0, 0.0),
            fov_deg: 60.0,
        }
    }
}

/// Interpolated, render-only pose of one entity (never written back to the core).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RenderPose {
    pub entity: EntityId,
    pub position_m: Vec3,
    pub attitude: Quat,
    pub alpha: f64,
}

/// Time mapping exposed to the render layer: coordinate time vs proper time of an entity.
#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
pub struct RenderTimeMap {
    pub tick: u64,
    pub coord_time: f64,
    pub proper_time_entity0: Option<f64>,
}

/// Read-only render host skeleton. Consumes snapshots/events; has no command surface.
pub struct RenderHost {
    pub mode: RenderMode,
    pub camera: CameraState,
    pub latest: Option<FullSnapshot>,
    previous: Option<FullSnapshot>,
    /// Event notifications received since the last frame (drained by the UI layer).
    pub event_inbox: Vec<SimEvent>,
    pub frames_rendered: u64,
    pub last_time_map: Option<RenderTimeMap>,
}

impl RenderHost {
    pub fn new(mode: RenderMode) -> Self {
        Self {
            mode,
            camera: CameraState::default(),
            latest: None,
            previous: None,
            event_inbox: Vec::new(),
            frames_rendered: 0,
            last_time_map: None,
        }
    }

    /// Receive a full snapshot (initial, or after reconnect / frame rebase).
    pub fn on_full_snapshot(&mut self, snapshot: FullSnapshot) {
        self.previous = self.latest.take();
        self.latest = Some(snapshot);
    }

    /// Receive a delta snapshot and merge it into the retained render-side state.
    pub fn on_delta_snapshot(&mut self, delta: DeltaSnapshot) {
        let Some(latest) = self.latest.as_mut() else {
            return;
        };
        let mut store = StateStore::default();
        for e in &latest.entities {
            store.entities.insert(e.id, e.clone());
        }
        let mut domains = latest.domain_states.clone();
        delta.apply_to(&mut store, &mut domains);
        let old = self.latest.take().unwrap();
        let merged = FullSnapshot {
            tick: delta.tick,
            coord_time: delta.coord_time,
            entities: store.entities.into_values().collect(),
            frames: delta.frames,
            domain_states: domains,
            event_count: old.event_count,
        };
        self.previous = Some(old);
        self.latest = Some(merged);
    }

    pub fn on_event(&mut self, event: SimEvent) {
        self.event_inbox.push(event);
    }

    /// Interpolate between the previous and latest snapshots by `alpha` in [0, 1].
    /// Interpolation lives entirely in the render layer; the core never interpolates.
    pub fn interpolate_entity(&self, entity: EntityId, alpha: f64) -> Option<RenderPose> {
        let alpha = alpha.clamp(0.0, 1.0);
        let latest = self.latest.as_ref()?;
        let cur = latest.entity(entity)?;
        match self.previous.as_ref().and_then(|p| p.entity(entity)) {
            Some(prev) => Some(RenderPose {
                entity,
                position_m: prev.body.pos.lerp(cur.body.pos, alpha),
                attitude: slerp_quat(prev.body.attitude, cur.body.attitude, alpha),
                alpha,
            }),
            None => Some(RenderPose {
                entity,
                position_m: cur.body.pos,
                attitude: cur.body.attitude,
                alpha: 1.0,
            }),
        }
    }

    /// Produce a render-side frame description (data only; no graphics backend here).
    pub fn render_frame(&mut self, alpha: f64) -> Option<serde_json::Value> {
        let latest = self.latest.as_ref()?;
        let poses: Vec<serde_json::Value> = latest
            .entities
            .iter()
            .filter_map(|e| self.interpolate_entity(e.id, alpha))
            .map(|p| {
                serde_json::json!({
                    "entity": p.entity,
                    "position_m": p.position_m.to_array(),
                    "attitude": [p.attitude.w, p.attitude.x, p.attitude.y, p.attitude.z],
                    "alpha": p.alpha,
                })
            })
            .collect();
        self.last_time_map = Some(RenderTimeMap {
            tick: latest.tick,
            coord_time: latest.coord_time,
            proper_time_entity0: None,
        });
        self.frames_rendered += 1;
        Some(serde_json::json!({
            "mode": self.mode,
            "tick": latest.tick,
            "coord_time": latest.coord_time,
            "camera": self.camera,
            "poses": poses,
            "pending_events": self.event_inbox.len(),
            "domain_keys": latest.domain_states.keys().collect::<Vec<_>>(),
        }))
    }
}

/// Debug overlay data structure: reference frame hierarchy + event markers + causal links.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct DebugOverlay {
    pub frame_names: Vec<String>,
    pub event_markers: Vec<(u64, String)>,
    pub causal_links: Vec<(u64, u64)>,
}

impl DebugOverlay {
    pub fn from_host(host: &RenderHost) -> Self {
        let mut overlay = DebugOverlay::default();
        if let Some(s) = &host.latest {
            overlay.frame_names = s.frames.nodes.values().map(|f| f.name.clone()).collect();
        }
        for ev in &host.event_inbox {
            overlay.event_markers.push((ev.id, ev.kind.clone()));
            if let Some(cause) = ev.causal_parent {
                overlay.causal_links.push((cause, ev.id));
            }
        }
        overlay
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use pcw_core::simulation::Simulation;
    use pcw_verify::scenarios::fixed_step_scenario;

    #[test]
    fn host_interpolates_between_snapshots_without_touching_core() {
        let sc = fixed_step_scenario();
        let mut sim = Simulation::new(&sc).unwrap();
        let hash_before = sim.state_hash();
        let mut host = RenderHost::new(RenderMode::Realtime);
        host.on_full_snapshot(sim.full_snapshot());
        assert!(host.latest.is_some());
        let tick0 = host.latest.clone().unwrap();
        sim.advance(20).unwrap();
        let hash_after_core = sim.state_hash();
        host.on_full_snapshot(sim.full_snapshot());
        let pose = host.interpolate_entity(1, 0.5).expect("entity 1 pose");
        let p0 = tick0.entity(1).unwrap().body.pos;
        let p1 = host.latest.as_ref().unwrap().entity(1).unwrap().body.pos;
        let expected = p0.lerp(p1, 0.5);
        assert!((pose.position_m - expected).norm() < 1e-9);
        let frame = host.render_frame(0.5).unwrap();
        assert_eq!(frame["tick"], 20);
        assert_eq!(frame["mode"], "realtime");
        assert!(frame["poses"].as_array().unwrap().len() >= 1);
        assert_eq!(host.frames_rendered, 1);
        assert_eq!(host.last_time_map.unwrap().tick, 20);
        // The core simulation is untouched by render-host activity.
        assert_eq!(sim.state_hash(), hash_after_core);
        assert_ne!(hash_before, hash_after_core);
    }

    #[test]
    fn delta_snapshot_merge_matches_full_and_events_are_consumed_read_only() {
        let sc = fixed_step_scenario();
        let mut sim = Simulation::new(&sc).unwrap();
        let mut host = RenderHost::new(RenderMode::Debug);
        host.on_full_snapshot(sim.full_snapshot());
        let _ = sim.delta_snapshot(); // prime baseline at tick 0
        sim.advance(15).unwrap();
        let delta = sim.delta_snapshot();
        host.on_delta_snapshot(delta);
        let latest = host.latest.as_ref().unwrap();
        assert_eq!(latest.tick, 15);
        let sim_entity = sim.world.state.get(1).unwrap();
        let host_entity = latest.entity(1).unwrap();
        assert!((host_entity.body.pos - sim_entity.body.pos).norm() < 1e-12);
        let ev = sim.world.events.events.last().cloned().unwrap_or(SimEvent {
            id: 999_999,
            tick: 15,
            kind: "Test".to_string(),
            source: "test".to_string(),
            entity: None,
            message: "msg".to_string(),
            data: serde_json::json!({}),
            causal_parent: None,
        });
        host.on_event(ev.clone());
        let overlay = DebugOverlay::from_host(&host);
        assert!(overlay.event_markers.iter().any(|(id, _)| *id == ev.id));
        assert!(!overlay.frame_names.is_empty());
    }
}