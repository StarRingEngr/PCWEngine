//! Flight-control domain: attitude target management (local ENU), quaternion error PD control,
//! TVC gimbal allocation with rate/actuator limits, RCS/reaction-wheel residual torque,
//! mass-distribution-aware rigid-body torque integration with gyroscopic coupling, and
//! ground-hold behaviour. Enabled only when the scenario includes this domain.

use crate::domain::propulsion::{gimbal_dir, operating_point, EngineSpec, STANDARD_GRAVITY};
use crate::domain::{compute_interval, DomainModel, ModelMeta, PrecisionLevel};
use crate::math::{clamp, Quat, Vec3};
use crate::state::{
    AttitudeTargetState, Entity, EntityId, FlightControlRuntimeState,
};
use crate::world::World;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct FlightControlConfig {
    pub enabled: bool,
    /// Whether attitude control is allowed while grounded (default false: hold attitude).
    pub allow_ground_rotation: bool,
    /// Closed-loop natural frequency (rad/s) used with each axis inertia -> Kp = I * wn².
    pub natural_frequency_rad_s: f64,
    /// Damping ratio: Kd = 2 * zeta * wn * I.
    pub damping_ratio: f64,
    /// Max target attitude slew rate for keyboard stick input (deg/s).
    pub max_target_rate_deg_s: f64,
    /// Attitude error vector saturation limit (deg) used inside PD.
    pub attitude_error_limit_deg: f64,
    /// Optional cap on desired angular-rate demand (deg/s), used as an extra anti-windup guard.
    pub max_desired_angular_rate_deg_s: f64,
    /// Default TVC limits when an engine does not specify its own.
    pub tvc_max_gimbal_angle_deg: f64,
    pub tvc_max_gimbal_rate_deg_s: f64,
    pub tvc_actuator_time_constant_s: f64,
    /// Engines below this fraction of nominal vacuum thrust have no effective TVC authority.
    pub tvc_min_thrust_fraction: f64,
    /// RCS / reaction-wheel torque limits per body axis [pitch(X), yaw(Y), roll(Z)] (N·m).
    pub rcs_torque_nm: Vec3,
    /// RCS torque response time constant (s).
    pub rcs_response_time_s: f64,
    /// Integral time constant for steady aerodynamic-trim disturbance rejection (s); 0 disables.
    pub integral_time_constant_s: f64,
    /// Anti-windup clamp on each body-axis error integral (rad·s).
    pub integral_limit_rad_s: f64,
    pub step_ticks: Option<u32>,
}

impl Default for FlightControlConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            allow_ground_rotation: false,
            natural_frequency_rad_s: 2.2,
            damping_ratio: 0.9,
            max_target_rate_deg_s: 15.0,
            attitude_error_limit_deg: 30.0,
            max_desired_angular_rate_deg_s: 45.0,
            tvc_max_gimbal_angle_deg: 8.0,
            tvc_max_gimbal_rate_deg_s: 20.0,
            tvc_actuator_time_constant_s: 0.08,
            tvc_min_thrust_fraction: 0.03,
            rcs_torque_nm: Vec3::new(12_000.0, 12_000.0, 4_000.0),
            rcs_response_time_s: 0.08,
            integral_time_constant_s: 2.0,
            integral_limit_rad_s: 0.8,
            step_ticks: None,
        }
    }
}

/// Convert a proper rotation matrix (columns = body axis images in parent coords) to quaternion.
pub fn quat_from_rotation_matrix(r: [[f64; 3]; 3]) -> Quat {
    let tr = r[0][0] + r[1][1] + r[2][2];
    let q = if tr > 0.0 {
        let s = (tr + 1.0).sqrt() * 2.0;
        Quat {
            w: 0.25 * s,
            x: (r[2][1] - r[1][2]) / s,
            y: (r[0][2] - r[2][0]) / s,
            z: (r[1][0] - r[0][1]) / s,
        }
    } else if r[0][0] > r[1][1] && r[0][0] > r[2][2] {
        let s = (1.0 + r[0][0] - r[1][1] - r[2][2]).sqrt() * 2.0;
        Quat {
            w: (r[2][1] - r[1][2]) / s,
            x: 0.25 * s,
            y: (r[0][1] + r[1][0]) / s,
            z: (r[0][2] + r[2][0]) / s,
        }
    } else if r[1][1] > r[2][2] {
        let s = (1.0 + r[1][1] - r[0][0] - r[2][2]).sqrt() * 2.0;
        Quat {
            w: (r[0][2] - r[2][0]) / s,
            x: (r[0][1] + r[1][0]) / s,
            y: 0.25 * s,
            z: (r[1][2] + r[2][1]) / s,
        }
    } else {
        let s = (1.0 + r[2][2] - r[0][0] - r[1][1]).sqrt() * 2.0;
        Quat {
            w: (r[1][0] - r[0][1]) / s,
            x: (r[0][2] + r[2][0]) / s,
            y: (r[1][2] + r[2][1]) / s,
            z: 0.25 * s,
        }
    };
    q.normalize()
}

pub fn target_quat_from_az_el_roll(az_deg: f64, el_deg: f64, roll_deg: f64) -> Quat {
    let az = az_deg.to_radians();
    let el = el_deg.to_radians();
    let roll = roll_deg.to_radians();
    // ENU frame components: x=East, y=North, z=Up. Nose (-Z body) direction.
    let f = Vec3::new(el.cos() * az.sin(), el.cos() * az.cos(), el.sin());
    let z_b = -f; // body +Z image (tail direction)
    let north = Vec3::new(0.0, 1.0, 0.0);
    let mut x0 = north.reject_from(f);
    if x0.norm() < 1e-6 {
        x0 = Vec3::new(0.0, 0.0, 1.0).reject_from(f);
    }
    let x0 = x0.normalized();
    let y_b = z_b.cross(x0).normalized();
    // Positive roll = right-handed rotation about body +Z (body X rotates toward body Y).
    let x_img = x0 * roll.cos() + y_b * roll.sin();
    let y_img = -x0 * roll.sin() + y_b * roll.cos();
    let r = [
        [x_img.x, y_img.x, z_b.x],
        [x_img.y, y_img.y, z_b.y],
        [x_img.z, y_img.z, z_b.z],
    ];
    quat_from_rotation_matrix(r)
}

/// Decompose a body->local_enu quaternion into azimuth/elevation/roll. Roll is unwrapped near
/// `prev_roll_deg` to avoid 360° jumps during keyboard slewing.
pub fn decompose_target_quat(q: Quat, prev_roll_deg: f64) -> (f64, f64, f64) {
    let q = q.normalize();
    let f = q.rotate_vec(Vec3::new(0.0, 0.0, -1.0));
    let el = clamp(f.z, -1.0, 1.0).asin();
    let az = f.x.atan2(f.y);
    let mut az_deg = az.to_degrees().rem_euclid(360.0);
    if az_deg >= 360.0 {
        az_deg -= 360.0;
    }
    let el_deg = el.to_degrees();
    let q0 = target_quat_from_az_el_roll(az_deg, el_deg, 0.0);
    let q_rel = q0.conj().mul(q).normalize();
    let roll = 2.0 * q_rel.z.atan2(q_rel.w);
    let mut roll_deg = roll.to_degrees();
    roll_deg += 360.0 * ((prev_roll_deg - roll_deg) / 360.0).round();
    (az_deg, el_deg, roll_deg)
}

/// Local ENU basis vectors expressed in the entity's dominant frame coordinates.
pub fn local_enu_basis(world: &World, e: &Entity) -> (Vec3, Vec3, Vec3) {
    let body_id = world
        .ambient
        .body
        .or_else(|| world.frames.central_body(e.frame))
        .unwrap_or(e.frame);
    let p_here = e.frame_pos();
    let p_body = if body_id == e.frame {
        p_here
    } else {
        world
            .frames
            .origin_in(e.frame, body_id)
            .map(|(o, _)| p_here + o)
            .unwrap_or(p_here)
    };
    let up = p_body.normalized();
    let up = if up.norm() > 0.5 {
        up
    } else {
        Vec3::new(1.0, 0.0, 0.0)
    };
    // Reference north: inertial +Z of the body frame (Earth spin axis), projected on tangent plane.
    let reference = Vec3::new(0.0, 0.0, 1.0);
    let mut north = reference.reject_from(up);
    if north.norm() < 1e-6 {
        north = Vec3::X.reject_from(up);
    }
    let north = north.normalized();
    let east = north.cross(up).normalized();
    (up, east, north)
}

/// Current body->local_enu quaternion.
pub fn quat_body_to_enu(world: &World, e: &Entity) -> Quat {
    let (up, east, north) = local_enu_basis(world, e);
    // R_enu_from_entity: rows are E, N, U coordinates in entity frame.
    let r = [
        [east.x, east.y, east.z],
        [north.x, north.y, north.z],
        [up.x, up.y, up.z],
    ];
    let q_ent_to_enu = quat_from_rotation_matrix(r);
    q_ent_to_enu.mul(e.body.attitude).normalize()
}

/// Body-frame shortest-arc attitude error to a target expressed as body->local_enu quaternion.
pub fn attitude_error_body(world: &World, e: &Entity, target_q_enu: Quat) -> (Vec3, f64) {
    let q_cur = quat_body_to_enu(world, e);
    let mut q_err = q_cur.conj().mul(target_q_enu.normalize()).normalize();
    if q_err.w < 0.0 {
        q_err = Quat {
            w: -q_err.w,
            x: -q_err.x,
            y: -q_err.y,
            z: -q_err.z,
        };
    }
    let v = Vec3::new(q_err.x, q_err.y, q_err.z);
    let s = v.norm();
    let angle = 2.0 * s.atan2(q_err.w);
    let axis = if s > 1e-12 { v / s } else { Vec3::ZERO };
    (axis * angle, angle.to_degrees())
}

pub fn target_quat_from_state(t: &AttitudeTargetState) -> Quat {
    target_quat_from_az_el_roll(t.azimuth_deg, t.elevation_deg, t.roll_deg)
}

pub fn quat_to_array(q: Quat) -> [f64; 4] {
    [q.w, q.x, q.y, q.z]
}

pub fn array_to_quat(a: [f64; 4]) -> Quat {
    Quat {
        w: a[0],
        x: a[1],
        y: a[2],
        z: a[3],
    }
    .normalize()
}

pub fn quat_sign_continuous(new_q: Quat, prev: Quat) -> Quat {
    let dot = new_q.w * prev.w + new_q.x * prev.x + new_q.y * prev.y + new_q.z * prev.z;
    if dot < 0.0 {
        Quat {
            w: -new_q.w,
            x: -new_q.x,
            y: -new_q.y,
            z: -new_q.z,
        }
    } else {
        new_q
    }
}

/// Initialize flight-control runtime for an entity using the local ENU default zenith target.
pub fn init_runtime(world: &World, e: &mut Entity) {
    let mut target = AttitudeTargetState::default();
    let q = target_quat_from_az_el_roll(target.azimuth_deg, target.elevation_deg, target.roll_deg);
    target.quat_body_to_frame = quat_to_array(q);
    let fc = FlightControlRuntimeState {
        target,
        ..FlightControlRuntimeState::default()
    };
    e.flight_control = Some(fc);
    let (_, err) = attitude_error_body(world, e, q);
    if let Some(fc) = e.flight_control.as_mut() {
        fc.attitude_error_deg = err;
    }
}

pub struct FlightControlModel {
    cfg: FlightControlConfig,
    dt_core: f64,
    interval: u32,
}

impl FlightControlModel {
    pub fn from_config(cfg_value: &Value, dt_core: f64) -> Result<Self, String> {
        let cfg: FlightControlConfig =
            serde_json::from_value(cfg_value.clone()).map_err(|e| format!("flight_control config: {e}"))?;
        if !(cfg.natural_frequency_rad_s > 0.0) || !cfg.natural_frequency_rad_s.is_finite() {
            return Err("flight_control: natural_frequency_rad_s must be positive".to_string());
        }
        if !(cfg.damping_ratio > 0.0) || !cfg.damping_ratio.is_finite() {
            return Err("flight_control: damping_ratio must be positive".to_string());
        }
        if !(cfg.max_target_rate_deg_s > 0.0) || !cfg.max_target_rate_deg_s.is_finite() {
            return Err("flight_control: max_target_rate_deg_s must be positive".to_string());
        }
        if !(cfg.attitude_error_limit_deg > 0.0) || cfg.attitude_error_limit_deg > 180.0 {
            return Err("flight_control: attitude_error_limit_deg must be in (0,180]".to_string());
        }
        if cfg.rcs_torque_nm.x < 0.0 || cfg.rcs_torque_nm.y < 0.0 || cfg.rcs_torque_nm.z < 0.0 {
            return Err("flight_control: rcs_torque_nm components must be non-negative".to_string());
        }
        if !(cfg.rcs_response_time_s >= 0.0) || !cfg.rcs_response_time_s.is_finite() {
            return Err("flight_control: rcs_response_time_s must be non-negative".to_string());
        }
        if !(cfg.integral_time_constant_s >= 0.0)
            || !cfg.integral_time_constant_s.is_finite()
            || !(cfg.integral_limit_rad_s >= 0.0)
            || !cfg.integral_limit_rad_s.is_finite()
        {
            return Err("flight_control: integral_time_constant_s/integral_limit_rad_s invalid".to_string());
        }
        let interval = compute_interval(dt_core, cfg.step_ticks, dt_core);
        let interval = interval.max(1);
        Ok(Self {
            cfg,
            dt_core,
            interval,
        })
    }
}

#[derive(Clone)]
struct EngineAlloc {
    uid: u32,
    spec: EngineSpec,
    mount: Vec3,
    cur_p_rad: f64,
    cur_y_rad: f64,
    max_g_rad: f64,
    max_rate_rad_s: f64,
    tau_s: f64,
    thrust_est: f64,
    col_p: Vec3,
    col_y: Vec3,
    gimbal_saturated: bool,
}


/// Solve a small dense symmetric linear system A x = b (Gaussian elimination with partial pivot).
fn solve_linear(mut a: Vec<Vec<f64>>, mut b: Vec<f64>) -> Vec<f64> {
    let n = b.len();
    for col in 0..n {
        let mut piv = col;
        let mut best = a[col][col].abs();
        for row in (col + 1)..n {
            if a[row][col].abs() > best {
                best = a[row][col].abs();
                piv = row;
            }
        }
        if best < 1e-18 {
            continue;
        }
        if piv != col {
            a.swap(col, piv);
            b.swap(col, piv);
        }
        let d = a[col][col];
        for row in (col + 1)..n {
            let f = a[row][col] / d;
            if f != 0.0 {
                for c in col..n {
                    a[row][c] -= f * a[col][c];
                }
                b[row] -= f * b[col];
            }
        }
    }
    let mut x = vec![0.0; n];
    for i in (0..n).rev() {
        if a[i][i].abs() < 1e-18 {
            x[i] = 0.0;
            continue;
        }
        let mut s = b[i];
        for j in (i + 1)..n {
            s -= a[i][j] * x[j];
        }
        x[i] = s / a[i][i];
    }
    x
}

impl FlightControlModel {
    fn step_entity(&self, world: &mut World, id: EntityId, dt: f64) {
        let Some(snap) = world.state.get(id).cloned() else {
            return;
        };
        let Some(fc_prev) = snap.flight_control.clone() else {
            return;
        };
        let Some(asm) = snap.assembly.clone() else {
            // Still allow target/error bookkeeping for entities without an assembly.
            let q_target = target_quat_from_state(&fc_prev.target);
            let (_, err) = attitude_error_body(world, &snap, q_target);
            if let Some(e) = world.state.get_mut(id) {
                if let Some(fc) = e.flight_control.as_mut() {
                    fc.attitude_error_deg = err;
                }
            }
            return;
        };

        // 1) Target management: reconstruct target from az/el/roll in current local ENU,
        //    then apply keyboard stick slew (fixed max target angular rate in body axes).
        let prev_roll = fc_prev.target.roll_deg;
        let mut q_base = target_quat_from_az_el_roll(
            fc_prev.target.azimuth_deg,
            fc_prev.target.elevation_deg,
            prev_roll,
        );
        let stick = Vec3::new(
            snap.control.pitch.clamp(-1.0, 1.0),
            snap.control.yaw.clamp(-1.0, 1.0),
            snap.control.roll.clamp(-1.0, 1.0),
        );
        let mut az = fc_prev.target.azimuth_deg;
        let mut el = fc_prev.target.elevation_deg;
        let mut roll = prev_roll;
        if stick.norm_sq() > 1e-18 && dt > 0.0 {
            let rate = self.cfg.max_target_rate_deg_s.to_radians();
            let dtheta = stick * (rate * dt);
            let mag = dtheta.norm();
            let q_delta = if mag > 1e-15 {
                Quat::from_axis_angle(dtheta / mag, mag)
            } else {
                Quat::IDENTITY
            };
            let q_new = q_base.mul(q_delta).normalize();
            let (a2, e2, r2) = decompose_target_quat(q_new, prev_roll);
            az = a2;
            el = e2;
            roll = r2;
            q_base = target_quat_from_az_el_roll(az, el, roll);
        }
        let prev_q = array_to_quat(fc_prev.target.quat_body_to_frame);
        q_base = quat_sign_continuous(q_base, prev_q);

        let q_target = q_base;
        // v4: only losing the controller part removes attitude authority. Global crashed /
        // structure_failed / ground contact never auto-disable or reset flight control.
        let is_v4_mvp_entity = snap
            .assembly
            .as_ref()
            .map(|a| a.parts.iter().any(|p| p.mvp_visible))
            .unwrap_or(false);
        let has_controller_model = snap
            .assembly
            .as_ref()
            .map(|a| a.parts.iter().any(|p| p.kind == "controller" || (p.category == "command" && !p.def.contains("crew"))))
            .unwrap_or(false);
        let controller_alive = snap
            .assembly
            .as_ref()
            .map(|a| a.parts.iter().any(|p| {
                (p.kind == "controller" || (p.category == "command" && !p.def.contains("crew")))
                    && !p.destroyed && p.hp > 0.0
            }))
            .unwrap_or(false);
        let control_disabled = if is_v4_mvp_entity {
            !controller_alive
        } else {
            has_controller_model && !controller_alive
        };
        let (err_vec_raw, err_deg_raw) = attitude_error_body(world, &snap, q_target);
        let (err_vec, err_deg) = if control_disabled {
            (Vec3::ZERO, 0.0)
        } else {
            (err_vec_raw, err_deg_raw)
        };

        // Ground status: legacy uses landed/clearance + allow_ground_rotation; rigid-body mode
        // holds attitude only while the physical launch clamp is engaged. Once released, all
        // attitude authority comes from contact/torque physics, never a hard ground lock.
        let alt = world.entity_altitude(&snap);
        let contact_radius = snap.tag_f64("contact_radius", 0.0);
        let on_ground = snap.landed
            || alt <= 0.05
            || (contact_radius > 0.0 && alt - contact_radius <= 0.05);
        let rigid_model = snap
            .tags
            .get("ground_collision_model")
            .map(|s| s == "rigid_body")
            .unwrap_or(false);
        let is_v4_mvp = snap
            .assembly
            .as_ref()
            .map(|a| a.parts.iter().any(|p| p.mvp_visible))
            .unwrap_or(false);
        let ground_locked = if rigid_model {
            // Launch clamp only acts before liftoff; touchdown attitude is pure contact physics.
            snap.tag_bool("launch_clamp", true)
        } else if is_v4_mvp {
            false
        } else {
            on_ground && !self.cfg.allow_ground_rotation
        };
        let err_lim_mag = err_vec.norm().min(self.cfg.attitude_error_limit_deg.to_radians());
        let err_limited = if err_vec.norm() > 1e-15 {
            err_vec.normalized() * err_lim_mag
        } else {
            Vec3::ZERO
        };
        // Integral action rejects steady aerodynamic trim moments during ascent. Integrate only
        // when the attitude loop is not saturated / not in a large slew, and clamp to prevent windup.
        let mut integral = fc_prev.integral_error_rad_s;
        if ground_locked
            || self.cfg.integral_time_constant_s <= 0.0
            || fc_prev.gimbal_saturated
            || fc_prev.rcs_saturated
            || err_deg >= self.cfg.attitude_error_limit_deg
        {
            if ground_locked || self.cfg.integral_time_constant_s <= 0.0 {
                integral = Vec3::ZERO;
            }
        } else if dt > 0.0 {
            integral += err_limited * dt;
            let lim = self.cfg.integral_limit_rad_s;
            let n = integral.norm();
            if n > lim && n > 1e-15 {
                integral = integral * (lim / n);
            }
        }

        let mut engine_states = snap.engine_states.clone();
        let mut alloc_entries: Vec<EngineAlloc> = Vec::new();
        let throttle_in = snap.control.throttle.clamp(0.0, 1.0);
        let has_plan = snap.stage_plan.is_some();
        let ambient_pa = world.ambient_pressure(&snap);

        for part in &asm.parts {
            let Some(spec) = &part.engine else {
                continue;
            };
            if part.destroyed || part.hp <= 0.0 {
                continue;
            }
            let uid = part.uid;
            let st = engine_states.entry(uid).or_default();
            let gate = !control_disabled && if has_plan { st.active } else { true };
            let max_g_deg = if spec.gimbal_max_deg > 0.0 {
                if self.cfg.tvc_max_gimbal_angle_deg > 0.0 {
                    spec.gimbal_max_deg.min(self.cfg.tvc_max_gimbal_angle_deg)
                } else {
                    spec.gimbal_max_deg
                }
            } else {
                self.cfg.tvc_max_gimbal_angle_deg
            };
            let max_rate = if spec.gimbal_max_rate_deg_s > 0.0 {
                if self.cfg.tvc_max_gimbal_rate_deg_s > 0.0 {
                    spec.gimbal_max_rate_deg_s
                        .min(self.cfg.tvc_max_gimbal_rate_deg_s)
                } else {
                    spec.gimbal_max_rate_deg_s
                }
            } else {
                self.cfg.tvc_max_gimbal_rate_deg_s
            };
            let tau = if spec.gimbal_response_time_s > 0.0 {
                spec.gimbal_response_time_s
            } else {
                self.cfg.tvc_actuator_time_constant_s
            };
            let cur_p = st.gimbal_pitch_deg.to_radians();
            let cur_y = st.gimbal_yaw_deg.to_radians();

            let mut thrust_est = 0.0_f64;
            if gate && throttle_in > 0.0 && max_g_deg > 0.0 && spec.kind != crate::domain::propulsion::EngineKind::Ffre
            {
                let eff_est = st.throttle_effective.clamp(0.0, 1.0);
                let op = operating_point(spec, eff_est, ambient_pa, STANDARD_GRAVITY);
                if op.thrust_n > self.cfg.tvc_min_thrust_fraction.max(0.0) * spec.thrust_vac.max(0.0) {
                    thrust_est = op.thrust_n;
                }
            }
            let mut col_p = Vec3::ZERO;
            let mut col_y = Vec3::ZERO;
            if thrust_est > 0.0 && max_g_deg > 0.0 {
                let eps = 1e-4_f64;
                let pivot_local = part.pos_local + part.engine_pivot_offset;
                let tau_of = |p: f64, y: f64| pivot_local.cross(gimbal_dir(spec, p, y));
                col_p = (tau_of(cur_p + eps, cur_y) - tau_of(cur_p - eps, cur_y))
                    / (2.0 * eps)
                    * thrust_est;
                col_y = (tau_of(cur_p, cur_y + eps) - tau_of(cur_p, cur_y - eps))
                    / (2.0 * eps)
                    * thrust_est;
            }
            alloc_entries.push(EngineAlloc {
                uid,
                spec: spec.clone(),
                mount: part.pos_local + part.engine_pivot_offset,
                cur_p_rad: cur_p,
                cur_y_rad: cur_y,
                max_g_rad: max_g_deg.to_radians().max(0.0),
                max_rate_rad_s: max_rate.to_radians().max(0.0),
                tau_s: tau.max(0.0),
                thrust_est,
                col_p,
                col_y,
                gimbal_saturated: st.gimbal_saturated,
            });
        }

        // PD + gyroscopic feedforward in body axes. Kp/Kd use current mass-distribution inertia.
        let inertia = snap.body.inertia;
        let i_diag = inertia.diagonal();
        let wn = self.cfg.natural_frequency_rad_s;
        let zeta = self.cfg.damping_ratio;
        let kp = i_diag * (wn * wn);
        let kd = i_diag * (2.0 * zeta * wn);
        let ki = if self.cfg.integral_time_constant_s > 0.0 {
            kp * (1.0 / self.cfg.integral_time_constant_s)
        } else {
            Vec3::ZERO
        };
        let integral_torque = Vec3::new(ki.x * integral.x, ki.y * integral.y, ki.z * integral.z);
        let mut desired_net = Vec3::new(
            kp.x * err_limited.x - kd.x * snap.body.ang_vel.x + integral_torque.x,
            kp.y * err_limited.y - kd.y * snap.body.ang_vel.y + integral_torque.y,
            kp.z * err_limited.z - kd.z * snap.body.ang_vel.z + integral_torque.z,
        );
        // Extra anti-windup / angular-rate demand cap: cap torque so |alpha| <= cap.
        let max_rate_demand = self.cfg.max_desired_angular_rate_deg_s.to_radians();
        if max_rate_demand > 0.0 {
            let alpha_cap = kp * max_rate_demand; // torque scale = I*wn^2*rate
            desired_net = Vec3::new(
                clamp(desired_net.x, -alpha_cap.x.max(1.0), alpha_cap.x.max(1.0)),
                clamp(desired_net.y, -alpha_cap.y.max(1.0), alpha_cap.y.max(1.0)),
                clamp(desired_net.z, -alpha_cap.z.max(1.0), alpha_cap.z.max(1.0)),
            );
        }
        let omega = snap.body.ang_vel;
        let gyro = omega.cross(inertia.mul_vec(omega));
        let tau_des = desired_net + gyro;

        let mut gimbal_saturated = false;
        let mut rcs_saturated = false;
        let mut rcs_actual = fc_prev.rcs_torque_nm;
        let mut tau_tvc = Vec3::ZERO;

        if ground_locked || control_disabled {
            // Hold attitude on the pad under the launch clamp, or cut all control authority on a
            // crashed/structurally failed vehicle: drive gimbals to neutral and RCS to zero.
            for entry in &mut alloc_entries {
                let max_step = entry.max_rate_rad_s * dt;
                let p_new = if max_step > 0.0 {
                    entry.cur_p_rad + clamp(-entry.cur_p_rad, -max_step, max_step)
                } else {
                    0.0
                };
                let y_new = if max_step > 0.0 {
                    entry.cur_y_rad + clamp(-entry.cur_y_rad, -max_step, max_step)
                } else {
                    0.0
                };
                let p_new = if entry.tau_s > 0.0 && dt > 0.0 {
                    entry.cur_p_rad
                        + (1.0 - (-dt / entry.tau_s).exp()) * (p_new - entry.cur_p_rad)
                } else {
                    p_new
                };
                let y_new = if entry.tau_s > 0.0 && dt > 0.0 {
                    entry.cur_y_rad
                        + (1.0 - (-dt / entry.tau_s).exp()) * (y_new - entry.cur_y_rad)
                } else {
                    y_new
                };
                entry.cur_p_rad = p_new;
                entry.cur_y_rad = y_new;
                let st = engine_states.entry(entry.uid).or_default();
                st.gimbal_pitch_deg = p_new.to_degrees();
                st.gimbal_yaw_deg = y_new.to_degrees();
                st.gimbal_saturated = false;
            }
            rcs_actual = Vec3::ZERO;
        } else {
            // TVC allocation via damped least squares over all active gimbal columns.
            let n = alloc_entries.len();
            let ncols = n * 2;
            let mut dg = vec![0.0_f64; ncols];
            if ncols > 0 {
                let mut j = vec![vec![0.0_f64; ncols]; 3];
                let mut tau_cur = Vec3::ZERO;
                for (i, en) in alloc_entries.iter().enumerate() {
                    j[0][2 * i] = en.col_p.x;
                    j[1][2 * i] = en.col_p.y;
                    j[2][2 * i] = en.col_p.z;
                    j[0][2 * i + 1] = en.col_y.x;
                    j[1][2 * i + 1] = en.col_y.y;
                    j[2][2 * i + 1] = en.col_y.z;
                    if en.thrust_est > 0.0 {
                        let d = gimbal_dir(&en.spec, en.cur_p_rad, en.cur_y_rad);
                        tau_cur += en.mount.cross(d * en.thrust_est);
                    }
                }
                let rhs_tau = tau_des - tau_cur;
                // Normal equations (J^T J + lambda I) dg = J^T rhs.
                let mut ata = vec![vec![0.0_f64; ncols]; ncols];
                let mut atb = vec![0.0_f64; ncols];
                let mut max_col = 0.0_f64;
                for c in 0..ncols {
                    let col = Vec3::new(j[0][c], j[1][c], j[2][c]);
                    max_col = max_col.max(col.norm_sq());
                    atb[c] = col.dot(rhs_tau);
                    for c2 in 0..ncols {
                        let col2 = Vec3::new(j[0][c2], j[1][c2], j[2][c2]);
                        ata[c][c2] = col.dot(col2);
                    }
                }
                let lambda = (max_col * 1e-8).max(1e-12);
                for c in 0..ncols {
                    ata[c][c] += lambda;
                }
                dg = solve_linear(ata, atb);
                for x in &mut dg {
                    if !x.is_finite() {
                        *x = 0.0;
                    }
                }
            }
            for (i, en) in alloc_entries.iter_mut().enumerate() {
                let desired_p = en.cur_p_rad + dg[2 * i];
                let desired_y = en.cur_y_rad + dg[2 * i + 1];
                let (dp, dy, sat) = if en.max_g_rad > 0.0 && en.thrust_est > 0.0 {
                    let cp = clamp(desired_p, -en.max_g_rad, en.max_g_rad);
                    let cy = clamp(desired_y, -en.max_g_rad, en.max_g_rad);
                    let rate_lim = en.max_rate_rad_s * dt;
                    let step_p = if rate_lim > 0.0 {
                        clamp(cp - en.cur_p_rad, -rate_lim, rate_lim)
                    } else {
                        0.0
                    };
                    let step_y = if rate_lim > 0.0 {
                        clamp(cy - en.cur_y_rad, -rate_lim, rate_lim)
                    } else {
                        0.0
                    };
                    let sat = (desired_p - cp).abs() > 1e-9
                        || (desired_y - cy).abs() > 1e-9
                        || (cp - en.cur_p_rad - step_p).abs() > 1e-9
                        || (cy - en.cur_y_rad - step_y).abs() > 1e-9
                        || (en.cur_p_rad.abs() >= en.max_g_rad - 1e-9 && cp.abs() >= en.max_g_rad - 1e-9)
                        || (en.cur_y_rad.abs() >= en.max_g_rad - 1e-9 && cy.abs() >= en.max_g_rad - 1e-9);
                    let alpha = if en.tau_s > 0.0 && dt > 0.0 {
                        1.0 - (-dt / en.tau_s).exp()
                    } else {
                        1.0
                    };
                    (
                        en.cur_p_rad + alpha * step_p,
                        en.cur_y_rad + alpha * step_y,
                        sat,
                    )
                } else {
                    // No authority: decay towards zero under rate/actuator limits.
                    let rate_lim = en.max_rate_rad_s * dt;
                    let alpha = if en.tau_s > 0.0 && dt > 0.0 {
                        1.0 - (-dt / en.tau_s).exp()
                    } else {
                        1.0
                    };
                    let step_p = if rate_lim > 0.0 {
                        clamp(-en.cur_p_rad, -rate_lim, rate_lim)
                    } else {
                        -en.cur_p_rad
                    };
                    let step_y = if rate_lim > 0.0 {
                        clamp(-en.cur_y_rad, -rate_lim, rate_lim)
                    } else {
                        -en.cur_y_rad
                    };
                    (
                        en.cur_p_rad + alpha * step_p,
                        en.cur_y_rad + alpha * step_y,
                        false,
                    )
                };
                en.cur_p_rad = dp;
                en.cur_y_rad = dy;
                en.gimbal_saturated = sat;
                gimbal_saturated |= sat;
                let st = engine_states.entry(en.uid).or_default();
                st.gimbal_pitch_deg = dp.to_degrees();
                st.gimbal_yaw_deg = dy.to_degrees();
                st.gimbal_saturated = sat;
                if en.thrust_est > 0.0 {
                    let d = gimbal_dir(&en.spec, dp, dy);
                    tau_tvc += en.mount.cross(d * en.thrust_est);
                }
            }

            // RCS / reaction wheels take residual torque, clipped per body axis.
            let residual = tau_des - tau_tvc;
            let mut limits = self.cfg.rcs_torque_nm.abs();
            if is_v4_mvp_entity {
                // v4 MVP controller reaction wheels/gyro only provide a small trim authority,
                // well below the full-thrust gimbal torque (reported in reports/core/mvp_v4.md).
                limits = Vec3::new(limits.x.min(600.0), limits.y.min(600.0), limits.z.min(300.0));
            }
            let cmd = Vec3::new(
                clamp(residual.x, -limits.x, limits.x),
                clamp(residual.y, -limits.y, limits.y),
                clamp(residual.z, -limits.z, limits.z),
            );
            rcs_saturated = (residual.x - cmd.x).abs() > 1e-9
                || (residual.y - cmd.y).abs() > 1e-9
                || (residual.z - cmd.z).abs() > 1e-9;
            let alpha_rcs = if self.cfg.rcs_response_time_s > 0.0 && dt > 0.0 {
                1.0 - (-dt / self.cfg.rcs_response_time_s).exp()
            } else {
                1.0
            };
            rcs_actual = rcs_actual + (cmd - rcs_actual) * alpha_rcs;
            let sat_now = rcs_saturated
                || (limits.x > 0.0 && rcs_actual.x.abs() >= 0.999 * limits.x && cmd.x.abs() >= 0.999 * limits.x)
                || (limits.y > 0.0 && rcs_actual.y.abs() >= 0.999 * limits.y && cmd.y.abs() >= 0.999 * limits.y)
                || (limits.z > 0.0 && rcs_actual.z.abs() >= 0.999 * limits.z && cmd.z.abs() >= 0.999 * limits.z);
            rcs_saturated = sat_now;
        }

        // Aggregate gimbal diagnostics (mean over gimbaled engines; single engine = actual angles).
        let mut sum_p = 0.0;
        let mut sum_y = 0.0;
        let mut count = 0usize;
        for en in &alloc_entries {
            if let Some(st) = engine_states.get(&en.uid) {
                sum_p += st.gimbal_pitch_deg;
                sum_y += st.gimbal_yaw_deg;
                count += 1;
            }
        }
        let agg_p = if count > 0 { sum_p / count as f64 } else { 0.0 };
        let agg_y = if count > 0 { sum_y / count as f64 } else { 0.0 };
        let tvc_applied = if ground_locked { Vec3::ZERO } else { tau_tvc };

        if let Some(e) = world.state.get_mut(id) {
            let inv_inertia = e.body.inv_inertia;
            if ground_locked {
                e.body.ang_vel = Vec3::ZERO;
            } else {
                // Apply RCS torque and the gyroscopic coupling term once; TVC torque is applied
                // by propulsion using actual gimbal angles/thrust, aero by atmosphere.
                let net_torque = rcs_actual - gyro;
                e.body.ang_vel += inv_inertia.mul_vec(net_torque) * dt;
            }
            e.engine_states = engine_states;
            if let Some(fc) = e.flight_control.as_mut() {
                fc.target.frame = "local_enu".to_string();
                fc.target.azimuth_deg = az;
                fc.target.elevation_deg = el;
                fc.target.roll_deg = roll;
                fc.target.quat_body_to_frame = quat_to_array(q_target);
                fc.attitude_error_deg = err_deg;
                fc.gimbal_pitch_deg = agg_p;
                fc.integral_error_rad_s = integral;
                fc.gimbal_yaw_deg = agg_y;
                fc.gimbal_saturated = gimbal_saturated;
                fc.rcs_saturated = rcs_saturated;
                fc.rcs_torque_nm = rcs_actual;
                fc.tvc_torque_nm = tvc_applied;
            }
        }
    }
}

impl DomainModel for FlightControlModel {
    fn meta(&self) -> ModelMeta {
        ModelMeta {
            id: "flight_control".to_string(),
            name: "Attitude Flight Control".to_string(),
            precision: PrecisionLevel::Medium,
            step_hint_s: self.dt_core,
            step_ticks: self.cfg.step_ticks,
            verification_refs: vec!["06_AIAgent_Protocol#flight_control".to_string()],
            author: "PCWEngine AI".to_string(),
            description: "Local-ENU attitude target, quaternion-error PD with inertia-scaled gains, TVC gimbal allocation with rate/actuator limits, RCS/reaction-wheel residual torque, ground hold."
                .to_string(),
        }
    }

    fn interval_ticks(&self) -> u32 {
        self.interval
    }

    fn step(&mut self, world: &mut World, dt: f64) {
        let ids: Vec<EntityId> = world.state.entities.keys().copied().collect();
        for id in ids {
            // v7: no controlled assembly -> no attitude actuation (controller destroyed).
            let no_control = world
                .state
                .get(id)
                .map(|e| {
                    (e.tag_bool("controller_destroyed", false)
                        || e.assembly
                            .as_ref()
                        .map(|a| {
                            a.parts.iter().any(|p| {
                                p.kind == "controller" || (p.category == "command" && !p.def.contains("crew"))
                            })
                        })
                            .unwrap_or(false))
                        && e.controlled_assembly_id().is_none()
                })
                .unwrap_or(false);
            if no_control {
                continue;
            }
            self.step_entity(world, id, dt);
        }
    }

    fn save_state(&self) -> Value {
        json!({ "enabled": self.cfg.enabled })
    }

    fn load_state(&mut self, _v: &Value) -> Result<(), String> {
        Ok(())
    }
}

/// Validate and normalize a SetAttitudeTarget command payload against current target rules.
pub fn validate_attitude_request(
    frame: &Option<String>,
    azimuth_deg: f64,
    elevation_deg: f64,
    roll_deg: Option<f64>,
) -> Result<(f64, f64, Option<f64>), String> {
    if let Some(f) = frame {
        if f != "local_enu" {
            return Err(format!(
                "set_attitude_target: unsupported frame '{f}' (only 'local_enu' is supported)"
            ));
        }
    }
    if !azimuth_deg.is_finite() || !elevation_deg.is_finite() {
        return Err("set_attitude_target: azimuth_deg/elevation_deg must be finite".to_string());
    }
    if elevation_deg < -90.0 || elevation_deg > 90.0 {
        return Err("set_attitude_target: elevation_deg must be in [-90, 90]".to_string());
    }
    if let Some(r) = roll_deg {
        if !r.is_finite() || r < -180.0 || r > 180.0 {
            return Err("set_attitude_target: roll_deg must be in [-180, 180]".to_string());
        }
    }
    let az = azimuth_deg.rem_euclid(360.0);
    Ok((az, elevation_deg, roll_deg))
}