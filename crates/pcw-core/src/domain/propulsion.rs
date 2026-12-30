//! Propulsion domain: parametric performance models for chemical, electric, NTP, Z-pinch and the
//! reserved FFRE interface. Supports multiple engine parts per vessel, per-engine gimbal/TVC
//! states and a physically self-consistent isentropic nozzle model for members that declare
//! nozzle geometry / chamber pressure parameters.

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::event::kinds;
use crate::math::{Quat, Vec3};
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

/// Standard gravity used for Isp -> exhaust velocity conversion (m/s²).
pub const STANDARD_GRAVITY: f64 = 9.80665;

/// Rotate an engine thrust direction by gimbal pitch (about +X) then yaw (about +Y), both in
/// radians. Rotation order is R_x(pitch) * R_y(yaw) * dir0. Shared by propulsion, flight
/// control and Derived diagnostics so commanded and reported vectors cannot diverge.
pub fn gimbal_dir(spec: &EngineSpec, p_rad: f64, y_rad: f64) -> Vec3 {
    let d0 = {
        let n = spec.thrust_dir_body.norm();
        if n > 1e-12 {
            spec.thrust_dir_body / n
        } else {
            Vec3::new(0.0, 0.0, -1.0)
        }
    };
    Quat::from_axis_angle(Vec3::X, p_rad)
        .rotate_vec(Quat::from_axis_angle(Vec3::Y, y_rad).rotate_vec(d0))
}

/// Rotate an arbitrary body-frame vector by the same gimbal rotation convention.
pub fn gimbal_rotate_vec(p_rad: f64, y_rad: f64, v: Vec3) -> Vec3 {
    Quat::from_axis_angle(Vec3::X, p_rad)
        .rotate_vec(Quat::from_axis_angle(Vec3::Y, y_rad).rotate_vec(v))
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum EngineKind {
    Chemical,
    Electric,
    Ntp,
    ZPinch,
    Ffre,
}

impl EngineKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            EngineKind::Chemical => "chemical",
            EngineKind::Electric => "electric",
            EngineKind::Ntp => "ntp",
            EngineKind::ZPinch => "z_pinch",
            EngineKind::Ffre => "ffre",
        }
    }
}

fn default_power_resource() -> String {
    "power".to_string()
}
fn default_thrust_dir() -> Vec3 {
    // Rocket nose is -Z in pcw.craft/1; thrust pushes the vehicle along its nose.
    Vec3::new(0.0, 0.0, -1.0)
}
fn default_prop() -> String {
    "propellant".to_string()
}
fn default_gamma() -> f64 {
    1.2
}

/// Engine specification (parametric), with optional quasi-steady nozzle model parameters.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EngineSpec {
    pub kind: EngineKind,
    #[serde(default)]
    pub name: String,
    /// Vacuum thrust at full throttle (N).
    pub thrust_vac: f64,
    /// Vacuum specific impulse (s).
    pub isp_vac: f64,
    /// Propellant resource key (e.g. "propellant", "kerolox", "xenon").
    #[serde(default = "default_prop")]
    pub propellant: String,
    /// Electric / thermal power draw at full throttle (W). 0 for chemical.
    #[serde(default)]
    pub power_draw_w: f64,
    #[serde(default = "default_power_resource")]
    pub power_resource: String,
    /// Thrust force direction in body axes (nose is -Z).
    #[serde(default = "default_thrust_dir")]
    pub thrust_dir_body: Vec3,
    /// Propellant family: kerolox / methalox / hydrolox / other.
    #[serde(default)]
    pub propellant_kind: String,
    /// Nozzle exit area / throat area ratio (>1 enables the isentropic nozzle model).
    #[serde(default)]
    pub nozzle_area_ratio: f64,
    /// Full-throttle chamber pressure (Pa).
    #[serde(default)]
    pub chamber_pressure_pa: f64,
    /// Nozzle exit radius (m). Ae = pi * r_exit².
    #[serde(default)]
    pub nozzle_exit_radius_m: f64,
    /// Nozzle bell length (m); 0 disables the v4 divergence-efficiency model (legacy).
    #[serde(default)]
    pub nozzle_length_m: f64,
    /// Altitude where ambient pressure equals the full-throttle nozzle exit pressure (m).
    #[serde(default)]
    pub design_altitude_m: f64,
    /// Exhaust specific heat ratio gamma.
    #[serde(default = "default_gamma")]
    pub gamma: f64,
    /// Minimum steady-state throttle fraction when the engine is firing (0 = linear).
    #[serde(default)]
    pub min_throttle: f64,
    /// First-order throttle / chamber-pressure response time constant (s); 0 = instant.
    #[serde(default)]
    pub throttle_response_time_s: f64,
    /// Maximumn TVC gimbal deflection (deg); 0 = no gimbal authority.
    #[serde(default)]
    pub gimbal_max_deg: f64,
    /// Maximum TVC gimbal slew rate (deg/s).
    #[serde(default)]
    pub gimbal_max_rate_deg_s: f64,
    /// TVC actuator first-order time constant (s).
    #[serde(default)]
    pub gimbal_response_time_s: f64,
    /// Optional metadata (source / precision / reference).
    #[serde(default)]
    pub metadata: BTreeMap<String, String>,
}

impl Default for EngineSpec {
    fn default() -> Self {
        Self {
            kind: EngineKind::Chemical,
            name: String::new(),
            thrust_vac: 0.0,
            isp_vac: 1.0,
            propellant: "propellant".to_string(),
            power_draw_w: 0.0,
            power_resource: "power".to_string(),
            thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
            propellant_kind: String::new(),
            nozzle_area_ratio: 0.0,
            chamber_pressure_pa: 0.0,
            nozzle_exit_radius_m: 0.0,
            nozzle_length_m: 0.0,
            design_altitude_m: 0.0,
            gamma: 1.2,
            min_throttle: 0.0,
            throttle_response_time_s: 0.0,
            gimbal_max_deg: 0.0,
            gimbal_max_rate_deg_s: 0.0,
            gimbal_response_time_s: 0.0,
            metadata: BTreeMap::new(),
        }
    }
}

impl EngineSpec {
    pub fn chemical(name: &str, thrust_vac: f64, isp_vac: f64) -> Self {
        EngineSpec {
            kind: EngineKind::Chemical,
            name: name.to_string(),
            thrust_vac,
            isp_vac,
            propellant: "propellant".to_string(),
            ..EngineSpec::default()
        }
    }

    /// True when this engine declares a complete quasi-steady nozzle model.
    pub fn has_nozzle_model(&self) -> bool {
        self.kind == EngineKind::Chemical
            && self.nozzle_area_ratio > 1.0
            && self.chamber_pressure_pa > 0.0
            && self.nozzle_exit_radius_m > 0.0
            && self.thrust_vac > 0.0
            && self.isp_vac > 0.0
            && self.gamma > 1.0001
    }

    pub fn propellant_kind_label(&self) -> String {
        if !self.propellant_kind.trim().is_empty() {
            return self.propellant_kind.clone();
        }
        match self.propellant.as_str() {
            "kerolox" => "kerolox".to_string(),
            "methalox" => "methalox".to_string(),
            "hydrolox" => "hydrolox".to_string(),
            _ => "other".to_string(),
        }
    }

    pub fn exit_area_m2(&self) -> f64 {
        if self.nozzle_exit_radius_m > 0.0 {
            std::f64::consts::PI * self.nozzle_exit_radius_m * self.nozzle_exit_radius_m
        } else {
            0.0
        }
    }

    /// Full-throttle vacuum mass flow (kg/s) derived from the nominal thrust/Isp.
    pub fn full_throttle_mass_flow_kg_s(&self, g0: f64) -> f64 {
        if self.isp_vac > 0.0 {
            self.thrust_vac / (self.isp_vac * g0)
        } else {
            0.0
        }
    }

    /// Full-throttle exit pressure from the isentropic area-ratio relation (Pa).
    /// Returns 0 for legacy engines that have no nozzle parameters.
    pub fn full_throttle_exit_pressure_pa(&self) -> f64 {
        if !self.has_nozzle_model() {
            return 0.0;
        }
        let pr = exit_pressure_ratio(self.nozzle_area_ratio, self.gamma);
        pr * self.chamber_pressure_pa
    }

    /// Full-throttle exit velocity from F_vac = mdot*ve + pe*Ae (m/s).
    /// For legacy engines without a nozzle model returns effective exhaust velocity Isp*g0.
    pub fn full_throttle_exit_velocity_m_s(&self, g0: f64) -> f64 {
        if !self.has_nozzle_model() {
            return self.isp_vac * g0;
        }
        let mdot = self.full_throttle_mass_flow_kg_s(g0);
        if mdot <= 0.0 {
            return 0.0;
        }
        let pe = self.full_throttle_exit_pressure_pa();
        let ae = self.exit_area_m2();
        ((self.thrust_vac - pe * ae) / mdot).max(0.0)
    }
}

/// Solve the supersonic nozzle exit Mach number for an area ratio (ideal gas, gamma).
pub fn nozzle_exit_mach(area_ratio: f64, gamma: f64) -> Option<f64> {
    if !(area_ratio > 1.0) || !(gamma > 1.0) || !area_ratio.is_finite() || !gamma.is_finite() {
        return None;
    }
    let f = |m: f64| {
        (1.0 / m)
            * ((2.0 / (gamma + 1.0)) * (1.0 + 0.5 * (gamma - 1.0) * m * m))
                .powf((gamma + 1.0) / (2.0 * (gamma - 1.0)))
    };
    let mut lo = 1.0000001_f64;
    let mut hi = 2.0_f64;
    while f(hi) < area_ratio && hi < 200.0 {
        hi *= 2.0;
    }
    for _ in 0..120 {
        let mid = 0.5 * (lo + hi);
        if f(mid) < area_ratio {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    Some(0.5 * (lo + hi))
}

/// Isentropic exit-to-chamber pressure ratio pe/pc for an area ratio and gamma.
pub fn exit_pressure_ratio(area_ratio: f64, gamma: f64) -> f64 {
    let Some(m) = nozzle_exit_mach(area_ratio, gamma) else {
        return 0.0;
    };
    1.0 / (1.0 + 0.5 * (gamma - 1.0) * m * m).powf(gamma / (gamma - 1.0))
}

/// Complete operating point of one engine at a given effective power level and ambient pressure.
#[derive(Clone, Debug)]
pub struct EngineOperatingPoint {
    pub throttle: f64,
    pub thrust_n: f64,
    pub mass_flow_kg_s: f64,
    pub chamber_pressure_pa: f64,
    pub exit_pressure_pa: f64,
    pub ambient_pressure_pa: f64,
    pub area_ratio: f64,
    pub exit_radius_m: f64,
    pub exit_velocity_m_s: f64,
    pub design_altitude_m: f64,
    pub propellant_kind: String,
    pub mdot_full_kg_s: f64,
    pub mdot_full_vac_n: f64,
}

/// Evaluate the shared steady / quasi-steady thrust model used by propulsion, Derived and
/// CraftAnalysis. `effective_throttle` is the chamber-pressure/power fraction in [0,1].
pub fn operating_point(
    spec: &EngineSpec,
    effective_throttle: f64,
    ambient_pressure_pa: f64,
    g0: f64,
) -> EngineOperatingPoint {
    let t = effective_throttle.clamp(0.0, 1.0);
    let ambient = ambient_pressure_pa.max(0.0);
    if spec.has_nozzle_model() {
        let gamma = spec.gamma;
        let pr = exit_pressure_ratio(spec.nozzle_area_ratio, gamma);
        let ae = spec.exit_area_m2();
        let mdot_full = spec.full_throttle_mass_flow_kg_s(g0);
        let pe_full = pr * spec.chamber_pressure_pa;
        let ve = spec.full_throttle_exit_velocity_m_s(g0);
        let pc = spec.chamber_pressure_pa * t;
        let pe = pe_full * t;
        let mdot = mdot_full * t;
        let raw_thrust = if t > 0.0 {
            mdot * ve + (pe - ambient) * ae
        } else {
            0.0
        };
        let thrust = raw_thrust.max(0.0);
        EngineOperatingPoint {
            throttle: t,
            thrust_n: thrust,
            mass_flow_kg_s: if thrust > 0.0 { mdot } else { mdot },
            chamber_pressure_pa: pc,
            exit_pressure_pa: pe,
            ambient_pressure_pa: ambient,
            area_ratio: spec.nozzle_area_ratio,
            exit_radius_m: spec.nozzle_exit_radius_m,
            exit_velocity_m_s: ve,
            design_altitude_m: spec.design_altitude_m,
            propellant_kind: spec.propellant_kind_label(),
            mdot_full_kg_s: mdot_full,
            mdot_full_vac_n: spec.thrust_vac,
        }
    } else {
        let thrust = t * spec.thrust_vac;
        let mdot = if spec.isp_vac > 0.0 {
            thrust / (spec.isp_vac * g0)
        } else {
            0.0
        };
        EngineOperatingPoint {
            throttle: t,
            thrust_n: thrust,
            mass_flow_kg_s: mdot,
            chamber_pressure_pa: 0.0,
            exit_pressure_pa: 0.0,
            ambient_pressure_pa: ambient,
            area_ratio: 0.0,
            exit_radius_m: 0.0,
            exit_velocity_m_s: spec.isp_vac * g0,
            design_altitude_m: 0.0,
            propellant_kind: spec.propellant_kind_label(),
            mdot_full_kg_s: spec.full_throttle_mass_flow_kg_s(g0),
            mdot_full_vac_n: spec.thrust_vac,
        }
    }
}

/// Full-throttle vacuum operating point (ambient = 0).
pub fn full_throttle_vacuum_point(spec: &EngineSpec, g0: f64) -> EngineOperatingPoint {
    operating_point(spec, 1.0, 0.0, g0)
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct PropulsionConfig {
    pub g0: f64,
    pub step_ticks: Option<u32>,
}

impl Default for PropulsionConfig {
    fn default() -> Self {
        Self {
            g0: STANDARD_GRAVITY,
            step_ticks: None,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct PropulsionState {
    active: BTreeMap<EntityId, bool>,
    last_thrust: BTreeMap<EntityId, f64>,
    warned_ffre: BTreeSet<(EntityId, u32)>,
    depleted_reported: BTreeSet<(EntityId, u32)>,
}

pub struct PropulsionModel {
    cfg: PropulsionConfig,
    interval: u32,
    state: PropulsionState,
}

impl PropulsionModel {
    pub fn g0(&self) -> f64 {
        self.cfg.g0
    }

    pub fn from_config(cfg_value: &Value, dt_core: f64) -> Result<Self, String> {
        let cfg: PropulsionConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("propulsion config: {e}"))?;
        if !(cfg.g0 > 0.0) || !cfg.g0.is_finite() {
            return Err("propulsion g0 must be positive".to_string());
        }
        let interval = compute_interval(0.01, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            interval,
            state: PropulsionState::default(),
        })
    }
}

/// True if the engine part can reach at least one part holding propellant in the current
/// assembly joint graph (legacy entities without assembly are always supplied).
fn engine_has_fuel_supply(e: &crate::state::Entity, engine_uid: u32, prop_key: &str) -> bool {
    let Some(asm) = &e.assembly else { return true };
    let Some(eng) = asm.parts.iter().find(|p| p.uid == engine_uid) else { return false };
    if eng.destroyed || eng.hp <= 0.0 {
        return false;
    }
    let has_fuel = |uid: u32| -> bool {
        asm.parts
            .iter()
            .find(|p| p.uid == uid)
            .map(|p| {
                !p.destroyed
                    && p.hp > 0.0
                    && p.resources
                        .get(prop_key)
                        .map(|r| r.amount > 1e-12)
                        .unwrap_or(false)
            })
            .unwrap_or(false)
    };
    if has_fuel(engine_uid) {
        return true;
    }
    let mut seen = std::collections::BTreeSet::new();
    let mut stack = vec![engine_uid];
    seen.insert(engine_uid);
    while let Some(u) = stack.pop() {
        for j in &asm.joints {
            let v = if j.a == u { j.b } else if j.b == u { j.a } else { continue };
            if has_fuel(v) {
                return true;
            }
            if seen.insert(v) {
                stack.push(v);
            }
        }
    }
    false
}

impl DomainModel for PropulsionModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "propulsion".to_string(),
            name: "Parametric Propulsion".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: 0.01,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["10_Verification#3".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "Parametric thrust/Isp model with multi-engine parts, per-engine TVC gimbal states, resource-local propellant burn and an isentropic nozzle model (area ratio, chamber pressure, exit radius, ambient pressure)."
                .to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            let Some(snapshot) = world.state.get(id).cloned() else {
                continue;
            };
            let has_plan = snapshot.stage_plan.is_some();
            let throttle_in = snapshot.control.throttle.clamp(0.0, 1.0);
            let ambient_pa = world.ambient_pressure(&snapshot);
            let attitude = snapshot.body.attitude;

            // Collect engine descriptors (assembly parts first, legacy single-engine fallback).
            let mut engines: Vec<(u32, EngineSpec, Vec3, bool)> = Vec::new();
            if let Some(asm) = &snapshot.assembly {
                for p in &asm.parts {
                    if let Some(spec) = &p.engine {
                        let mount = p.pos_local + p.engine_pivot_offset;
                        engines.push((p.uid, spec.clone(), mount, true));
                    }
                }
            }
            if engines.is_empty() {
                if let Some(spec) = &snapshot.engine {
                    engines.push((0, spec.clone(), snapshot.engine_mount, false));
                }
            }
            if engines.is_empty() {
                world.diag.engine_active.insert(id, false);
                world.diag.thrust_n.insert(id, 0.0);
                world.diag.mass_flow_kg_s.insert(id, 0.0);
                continue;
            }

            let mut total_thrust = 0.0_f64;
            let mut total_mdot = 0.0_f64;
            let mut any_active = false;
            let mut any_burn = false;

            for (uid, spec, mount, is_part) in engines {
                let mut prev = snapshot
                    .engine_states
                    .get(&uid)
                    .cloned()
                    .unwrap_or_default();
                // v4: engine health and propellant-flow connectivity decide thrust, never
                // global crashed/structure_failed/touchdown. Destroyed engine loses thrust;
                // a separated supply tank naturally disconnects the flow graph.
                let engine_alive = snapshot
                    .assembly
                    .as_ref()
                    .and_then(|asm| asm.parts.iter().find(|p| p.uid == uid))
                    .map(|p| !p.destroyed && p.hp > 0.0)
                    .unwrap_or(true);
                let connected = if is_part {
                    engine_has_fuel_supply(&snapshot, uid, &spec.propellant)
                } else {
                    true
                };
                // v7: only the assembly containing the live primary controller has control
                // authority; a destroyed controller leaves no thrust anywhere.
                let has_control = snapshot.controlled_assembly_id().is_some();
                let gate = engine_alive && connected && has_control && if has_plan { prev.active } else { true };

                // FFRE reserved interface: no physics model yet.
                if spec.kind == EngineKind::Ffre {
                    if prev.producing_thrust {
                        prev.producing_thrust = false;
                        prev.last_thrust_n = 0.0;
                        prev.last_mdot_kg_s = 0.0;
                        prev.throttle_effective = 0.0;
                        if let Some(e) = world.state.get_mut(id) {
                            e.engine_states.insert(uid, prev.clone());
                        }
                        world.emit(
                            kinds::ENGINE_CUTOFF,
                            "propulsion",
                            Some(id),
                            "engine cutoff",
                            json!({"uid": uid, "engine": spec.name, "kind": spec.kind.as_str()}),
                        );
                    }
                    if throttle_in > 0.0 && self.state.warned_ffre.insert((id, uid)) {
                        world.emit(
                            kinds::PROPULSION_NOT_DEFINED,
                            "propulsion",
                            Some(id),
                            format!("FFRE engine '{}' is not defined; thrust suppressed", spec.name),
                            json!({"uid": uid, "engine": spec.name, "kind": "ffre", "reason": "definition pending (see 12_OpenItems.md)"}),
                        );
                    }
                    continue;
                }

                // Effective steady-state command with minimum-throttle shaping.
                let min_t = if spec.has_nozzle_model() {
                    spec.min_throttle.clamp(0.0, 0.95)
                } else {
                    0.0
                };
                let desired = if !gate || throttle_in <= 0.0 {
                    0.0
                } else {
                    min_t + (1.0 - min_t) * throttle_in
                };

                // Throttle / chamber-pressure spool lag. Zero command is an immediate cutoff.
                let tau = spec.throttle_response_time_s.max(0.0);
                let mut eff = if desired <= 0.0 {
                    0.0
                } else if tau > 0.0 {
                    let alpha = 1.0 - (-dt / tau).exp();
                    prev.throttle_effective + (desired - prev.throttle_effective) * alpha
                } else {
                    desired
                };
                eff = eff.clamp(0.0, 1.0);

                // Resource availability (assembly parts; sequential consumption avoids double spend).
                let power_avail = world
                    .state
                    .get(id)
                    .map(|e| e.available_resource(&spec.power_resource))
                    .unwrap_or(0.0);
                if eff > 0.0 && spec.power_draw_w > 0.0 {
                    let need = spec.power_draw_w * eff * dt;
                    if need > power_avail && need > 0.0 {
                        eff *= (power_avail / need).clamp(0.0, 1.0);
                    }
                }

                let mut op = operating_point(&spec, eff, ambient_pa, self.cfg.g0);
                let prop_key = spec.propellant.clone();
                let avail_now = {
                    let e = world.state.get(id).unwrap();
                    e.available_resource(&prop_key)
                };

                let mut depleted_now = false;
                if eff > 0.0 && spec.thrust_vac > 0.0 {
                    let want_burn = op.mass_flow_kg_s * dt;
                    if avail_now <= 1e-12 {
                        depleted_now = true;
                        eff = 0.0;
                        op = operating_point(&spec, 0.0, ambient_pa, self.cfg.g0);
                    } else if want_burn > avail_now && want_burn > 0.0 {
                        eff *= (avail_now / want_burn).clamp(0.0, 1.0);
                        op = operating_point(&spec, eff, ambient_pa, self.cfg.g0);
                    }
                }

                let mut consumed_prop = 0.0_f64;
                if eff > 0.0 && op.mass_flow_kg_s > 0.0 {
                    let want_burn = op.mass_flow_kg_s * dt;
                    let preferred = if is_part { Some(uid) } else { None };
                    if let Some(e) = world.state.get_mut(id) {
                        consumed_prop =
                            e.consume_resource_limited(&prop_key, want_burn, preferred);
                    }
                    if consumed_prop > 0.0 {
                        any_burn = true;
                    }
                    let scale = if want_burn > 0.0 {
                        (consumed_prop / want_burn).clamp(0.0, 1.0)
                    } else {
                        1.0
                    };
                    if scale < 0.999999 {
                        op = operating_point(
                            &spec,
                            eff * scale,
                            ambient_pa,
                            self.cfg.g0,
                        );
                        eff *= scale;
                    }
                    if consumed_prop <= 0.0 && throttle_in > 0.0 && gate {
                        depleted_now = true;
                    }
                }

                if eff > 0.0 && spec.power_draw_w > 0.0 {
                    let energy = spec.power_draw_w * eff * dt;
                    if energy > 0.0 {
                        let preferred = if is_part { Some(uid) } else { None };
                        let available_power = world
                            .state
                            .get(id)
                            .map(|e| e.available_resource(&spec.power_resource))
                            .unwrap_or(0.0)
                            .min(energy);
                        let used = if available_power <= 0.0 {
                            0.0
                        } else if let Some(e) = world.state.get_mut(id) {
                            e.consume_resource_limited(
                                &spec.power_resource,
                                available_power,
                                preferred,
                            )
                        } else {
                            0.0
                        };
                        if used > 0.0 {
                            any_burn = true;
                        }
                    }
                }

                let thrust = if eff > 0.0 { op.thrust_n } else { 0.0 };
                let mdot_actual = if eff > 0.0 { op.mass_flow_kg_s } else { 0.0 };

                // Thrust direction: nominal body direction with actual TVC gimbal angles.
                let dir0 = {
                    let n = spec.thrust_dir_body.norm();
                    if n > 1e-12 {
                        spec.thrust_dir_body / n
                    } else {
                        Vec3::new(0.0, 0.0, -1.0)
                    }
                };
                let p_rad = prev.gimbal_pitch_deg.to_radians();
                let y_rad = prev.gimbal_yaw_deg.to_radians();
                let dir_body =
                    Quat::from_axis_angle(Vec3::X, p_rad).rotate_vec(
                        Quat::from_axis_angle(Vec3::Y, y_rad).rotate_vec(dir0),
                    );
                let force_b = dir_body * thrust;
                let force_frame = attitude.rotate_vec(force_b);
                let torque_b = mount.cross(force_b);

                if thrust > 0.0 {
                    let mass = world
                        .state
                        .get(id)
                        .map(|e| e.body.mass.max(1e-9))
                        .unwrap_or(1.0);
                    let accel = force_frame / mass;
                    let ang_acc = if torque_b.norm_sq() > 0.0 {
                        world
                            .state
                            .get(id)
                            .map(|e| e.body.inv_inertia.mul_vec(torque_b))
                            .unwrap_or(Vec3::ZERO)
                    } else {
                        Vec3::ZERO
                    };
                    if let Some(e) = world.state.get_mut(id) {
                        e.body.vel += accel * dt;
                        if ang_acc.norm_sq() > 0.0 {
                            e.body.ang_vel += ang_acc * dt;
                        }
                    }
                    world.add_load_accel(id, accel);
                }

                let producing = thrust > 0.0;
                let was_producing = prev.producing_thrust;
                if producing && !was_producing {
                    world.emit(
                        kinds::ENGINE_IGNITION,
                        "propulsion",
                        Some(id),
                        format!("{} ignition", spec.name),
                        json!({
                            "uid": uid,
                            "engine": spec.name,
                            "kind": spec.kind.as_str(),
                            "thrust_n": thrust,
                            "mdot_kg_s": mdot_actual,
                            "chamber_pressure_pa": op.chamber_pressure_pa,
                            "exit_pressure_pa": op.exit_pressure_pa,
                            "ambient_pressure_pa": ambient_pa
                        }),
                    );
                }
                if !producing && was_producing {
                    world.emit(
                        kinds::ENGINE_CUTOFF,
                        "propulsion",
                        Some(id),
                        format!("{} cutoff", spec.name),
                        json!({
                            "uid": uid,
                            "engine": spec.name,
                            "kind": spec.kind.as_str(),
                            "reason": if depleted_now { "propellant_depleted" } else { "throttle_or_shutdown" }
                        }),
                    );
                }

                if depleted_now && throttle_in > 0.0 && gate {
                    if self.state.depleted_reported.insert((id, uid)) {
                        world.emit(
                            kinds::PROPELLANT_DEPLETED,
                            "propulsion",
                            Some(id),
                            format!("propellant '{}' depleted", prop_key),
                            json!({"uid": uid, "engine": spec.name, "resource": prop_key}),
                        );
                    }
                    if has_plan {
                        prev.active = false;
                    }
                } else if !depleted_now {
                    self.state.depleted_reported.remove(&(id, uid));
                }
                if !engine_alive {
                    prev.active = false;
                }

                prev.throttle_effective = eff;
                prev.producing_thrust = producing;
                prev.last_throttle = eff;
                prev.last_thrust_n = thrust;
                prev.last_mdot_kg_s = mdot_actual;
                prev.last_chamber_pressure_pa = op.chamber_pressure_pa;
                prev.last_exit_pressure_pa = op.exit_pressure_pa;
                prev.last_exit_velocity_m_s = op.exit_velocity_m_s;
                prev.last_ambient_pressure_pa = ambient_pa;
                if let Some(e) = world.state.get_mut(id) {
                    e.engine_states.insert(uid, prev);
                }

                total_thrust += thrust;
                total_mdot += mdot_actual;
                any_active = any_active || producing;
            }

            if any_burn {
                if let Some(e) = world.state.get_mut(id) {
                    e.recompute_mass_from_resources();
                }
            }

            world.diag.engine_active.insert(id, any_active);
            world.diag.thrust_n.insert(id, total_thrust);
            world.diag.mass_flow_kg_s.insert(id, total_mdot);
            self.state.active.insert(id, any_active);
            self.state.last_thrust.insert(id, total_thrust);
        }
    }

    fn save_state(&self) -> Value {
        serde_json::to_value(&self.state).unwrap_or(Value::Null)
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        self.state =
            serde_json::from_value(v.clone()).map_err(|e| format!("propulsion state: {e}"))?;
        Ok(())
    }
}