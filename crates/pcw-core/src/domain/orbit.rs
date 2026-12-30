//! Orbit domain: N-body / perturbed two-body gravity with configurable integrator
//! (RK4 fixed-step, velocity Verlet symplectic, adaptive Dormand–Prince 5(4)).

use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::integrator::{dopri5_integrate, rk4_step};
use crate::math::Vec3;
use crate::state::EntityId;
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct OrbitConfig {
    /// "rk4" | "verlet" | "dopri5"
    pub integrator: String,
    /// Include third-body / all-body perturbations (N-body). false = patched-conic two-body only.
    pub include_perturbations: bool,
    /// Integer sub-substeps per domain step.
    pub substeps: u32,
    pub rtol: f64,
    pub atol: f64,
    pub step_ticks: Option<u32>,
}

impl Default for OrbitConfig {
    fn default() -> Self {
        Self {
            integrator: "rk4".to_string(),
            include_perturbations: true,
            substeps: 1,
            rtol: 1e-10,
            atol: 1e-6,
            step_ticks: None,
        }
    }
}

pub struct OrbitModel {
    cfg: OrbitConfig,
    interval: u32,
    integration_failures: u64,
}

impl OrbitModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64) -> Result<Self, String> {
        let cfg: OrbitConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("orbit config: {e}"))?;
        match cfg.integrator.as_str() {
            "rk4" | "verlet" | "dopri5" => {}
            other => return Err(format!("orbit: unknown integrator '{other}'")),
        }
        if cfg.substeps == 0 || cfg.substeps > 1000 {
            return Err("orbit: substeps must be in 1..=1000".to_string());
        }
        if !(cfg.rtol > 0.0) || !(cfg.atol > 0.0) {
            return Err("orbit: tolerances must be positive".to_string());
        }
        let interval = compute_interval(10.0, cfg.step_ticks, dt_core);
        Ok(Self {
            cfg,
            interval,
            integration_failures: 0,
        })
    }
}

impl DomainModel for OrbitModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "orbit".to_string(),
            name: "Orbit (N-body / perturbed two-body)".to_string(),
            precision: PrecisionLevel::High,
            step_hint_s: 10.0,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec![
                "10_Verification#1".to_string(),
                "10_Verification#3".to_string(),
            ],
            author: "PCWEngine AI".to_string(),
            description: "Gravity integration over the FrameGraph; RK4/Verlet/DOPRI5.".to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        let substeps = self.cfg.substeps.max(1);
        let h = dt / substeps as f64;
        let include_pert = self.cfg.include_perturbations;
        let integrator = self.cfg.integrator.clone();

        for id in ids {
            let (frame, p0, v0) = match world.state.get(id) {
                Some(e) => {
                    // Fully destroyed inert wreck markers have zero live mass and are
                    // intentionally frozen (no gravity integration).
                    if e.body.mass <= 1e-6
                        || e.tags.get("inert_debris").map(|s| s == "true").unwrap_or(false)
                    {
                        continue;
                    }
                    (e.frame, e.frame_pos(), e.body.vel)
                }
                None => continue,
            };
            let frames = &world.frames;
            let accel = |p: Vec3| -> Vec3 {
                if include_pert {
                    frames.gravity_all(frame, p)
                } else {
                    frames.gravity_two_body(frame, p)
                }
            };
            match integrator.as_str() {
                "rk4" => {
                    let mut y = [p0.x, p0.y, p0.z, v0.x, v0.y, v0.z];
                    let mut f = |_t: f64, y: &[f64]| -> Vec<f64> {
                        let a = accel(Vec3::new(y[0], y[1], y[2]));
                        vec![y[3], y[4], y[5], a.x, a.y, a.z]
                    };
                    for s in 0..substeps {
                        y = rk4_step(&mut f, s as f64 * h, &y, h)
                            .try_into()
                            .unwrap_or(y);
                    }
                    let (p_new, v_new) = (
                        Vec3::new(y[0], y[1], y[2]),
                        Vec3::new(y[3], y[4], y[5]),
                    );
                    if let Some(e) = world.state.get_mut(id) {
                        e.set_frame_pos(p_new);
                        e.body.vel = v_new;
                    }
                }
                "verlet" => {
                    let mut p = p0;
                    let mut v = v0;
                    for _ in 0..substeps {
                        let a1 = accel(p);
                        let v_half = v + a1 * (0.5 * h);
                        p = p + v_half * h;
                        let a2 = accel(p);
                        v = v_half + a2 * (0.5 * h);
                    }
                    if let Some(e) = world.state.get_mut(id) {
                        e.set_frame_pos(p);
                        e.body.vel = v;
                    }
                }
                "dopri5" => {
                    let mut p = p0;
                    let mut v = v0;
                    for _ in 0..substeps {
                        let y0 = [p.x, p.y, p.z, v.x, v.y, v.z];
                        let mut f = |_t: f64, y: &[f64]| -> Vec<f64> {
                            let a = accel(Vec3::new(y[0], y[1], y[2]));
                            vec![y[3], y[4], y[5], a.x, a.y, a.z]
                        };
                        match dopri5_integrate(&mut f, 0.0, h, &y0, self.cfg.rtol, self.cfg.atol, h) {
                            Ok(sol) => {
                                let y = &sol.y;
                                p = Vec3::new(y[0], y[1], y[2]);
                                v = Vec3::new(y[3], y[4], y[5]);
                            }
                            Err(_) => {
                                self.integration_failures += 1;
                            }
                        }
                    }
                    if let Some(e) = world.state.get_mut(id) {
                        e.set_frame_pos(p);
                        e.body.vel = v;
                    }
                }
                _ => {}
            }
        }
        // Keep borrow checker happy about `frames` lifetime in closures above.
        let _ = &self.integration_failures;
    }

    fn save_state(&self) -> Value {
        json!({"integration_failures": self.integration_failures})
    }

    fn load_state(&mut self, v: &Value) -> Result<(), String> {
        if let Some(n) = v.get("integration_failures").and_then(|x| x.as_u64()) {
            self.integration_failures = n;
        }
        Ok(())
    }
}