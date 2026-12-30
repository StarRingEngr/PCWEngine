//! PCWCore: high-precision aerospace simulation core (no rendering, no UI, no Python, no CLR).
//!
//! Modules:
//! - `scheduler`: fixed-step tick scheduler, wall-clock pacing, budget throttling
//! - `state`: entities, resources, snapshots, sparse history, deterministic hashing
//! - `frames`: reference frame tree, SOI resolution, gravity
//! - `domain`: pluggable physics domains (orbit, atmosphere, ocean, ground, propulsion, thermal, structure)
//! - `builder`: part graph -> assembly mass-property aggregation
//! - `recorder`: recording, replay and determinism verification
//! - `command`: Command Interface Layer, permissions, audit log
//! - `sync`: multiplayer server-authoritative synchronisation
//! - `simulation`: facade tying everything together
#![recursion_limit = "512"]

pub mod builder;
pub mod command;
pub mod craft_edit;
pub mod derived;
pub mod domain;
pub mod event;
pub mod frames;
pub mod integrator;
pub mod math;
pub mod physics;
pub mod recorder;
pub mod scenario;
pub mod scheduler;
pub mod simulation;
pub mod stage;
pub mod state;
pub mod structural;
pub mod sync;
pub mod world;

pub use command::{Command, Permission, PermissionSet, Query};
pub use scenario::Scenario;
pub use simulation::Simulation;
pub use state::{Entity, EntityId};

/// Core version string reported by the protocol / C ABI.
pub const CORE_VERSION: &str = env!("CARGO_PKG_VERSION");pub mod v4;
