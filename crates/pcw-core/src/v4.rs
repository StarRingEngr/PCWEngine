//! v4 MVP helpers: single boundary conversion between the legacy internal body frame
//! (+Z tail, -Z nose) and the public craft-local frame (+X right/east, +Y up/nose, +Z back/south),
//! plus parametric frustum/engine geometry formulas shared by builder, editor and reports.

use crate::math::{Mat3, Quat, Vec3};

pub const TANK_STEEL_DENSITY: f64 = 7850.0;
pub const TANK_ALLOWABLE_PA: f64 = 120.0e6;
pub const TANK_DESIGN_PRESSURE_PA: f64 = 0.30e6;
pub const TANK_PROPELLANT_DENSITY: f64 = 1015.0;
pub const TANK_MIN_WALL_M: f64 = 0.0025;
pub const TANK_CAP_FACTOR: f64 = 1.5;
pub const TANK_ATTACHMENT_FACTOR: f64 = 1.10;
pub const CTRL_MIN_WALL_M: f64 = 0.0020;
pub const CTRL_CAP_M: f64 = 0.0030;
pub const CTRL_STIFFENER_FACTOR: f64 = 1.10;
pub const CTRL_AVIONICS_MASS_KG: f64 = 45.0;
pub const ENGINE_FIXED_BASE_MASS_KG: f64 = 280.0;
pub const ENGINE_BELL_MASS_REF_KG: f64 = 180.0;
pub const ENGINE_NOZZLE_LENGTH_REF_M: f64 = 0.78;
pub const ENGINE_EXIT_RADIUS_REF_M: f64 = 0.55;
pub const EARTH_RADIUS_M: f64 = 6_371_000.0;
pub const EARTH_MU_M3_S2: f64 = 398_600_441_800_000.0;

/// v4 craft-local direction -> legacy internal body direction.
pub fn v4_to_legacy(v: Vec3) -> Vec3 {
    Vec3::new(-v.z, v.x, -v.y)
}

/// Legacy internal body direction -> v4 craft-local direction.
pub fn legacy_to_v4(v: Vec3) -> Vec3 {
    Vec3::new(v.y, -v.z, -v.x)
}

/// Quaternion rotating legacy internal body axes into v4 craft-local axes:
/// legacy = R * v4 (columns = images of v4 X,Y,Z in legacy = Y,-Z,-X).
pub fn quat_legacy_from_v4() -> Quat {
    // columns: X_v -> (0,1,0), Y_v -> (0,0,-1), Z_v -> (-1,0,0)
    let m = [[0.0, 0.0, -1.0], [1.0, 0.0, 0.0], [0.0, -1.0, 0.0]];
    quat_from_matrix(&m)
}

fn quat_from_matrix(m: &[[f64; 3]; 3]) -> Quat {
    let tr = m[0][0] + m[1][1] + m[2][2];
    let q = if tr > 0.0 {
        let s = (tr + 1.0).sqrt() * 2.0;
        Quat { w: 0.25 * s, x: (m[2][1] - m[1][2]) / s, y: (m[0][2] - m[2][0]) / s, z: (m[1][0] - m[0][1]) / s }
    } else if m[0][0] > m[1][1] && m[0][0] > m[2][2] {
        let s = (1.0 + m[0][0] - m[1][1] - m[2][2]).sqrt() * 2.0;
        Quat { w: (m[2][1] - m[1][2]) / s, x: 0.25 * s, y: (m[0][1] + m[1][0]) / s, z: (m[0][2] + m[2][0]) / s }
    } else if m[1][1] > m[2][2] {
        let s = (1.0 + m[1][1] - m[0][0] - m[2][2]).sqrt() * 2.0;
        Quat { w: (m[0][2] - m[2][0]) / s, x: (m[0][1] + m[1][0]) / s, y: 0.25 * s, z: (m[1][2] + m[2][1]) / s }
    } else {
        let s = (1.0 + m[2][2] - m[0][0] - m[1][1]).sqrt() * 2.0;
        Quat { w: (m[1][0] - m[0][1]) / s, x: (m[0][2] + m[2][0]) / s, y: (m[1][2] + m[2][1]) / s, z: 0.25 * s }
    };
    q.normalize()
}

/// Convert legacy internal body->ENU attitude quaternion to craft-local->ENU.
pub fn attitude_legacy_to_v4(q_legacy_enu: Quat) -> Quat {
    q_legacy_enu.mul(quat_legacy_from_v4()).normalize()
}

/// Convert craft-local->ENU attitude quaternion to legacy internal body->ENU.
pub fn attitude_v4_to_legacy(q_v4_enu: Quat) -> Quat {
    q_v4_enu.mul(quat_legacy_from_v4().conj()).normalize()
}

/// Convert a legacy body-frame inertia matrix into the v4 craft-local axes.
pub fn inertia_legacy_to_v4(i_leg: &Mat3) -> Mat3 {
    // R columns: v4 X -> (0,1,0), v4 Y -> (0,0,-1), v4 Z -> (-1,0,0).
    let r = [[0.0, 0.0, -1.0], [1.0, 0.0, 0.0], [0.0, -1.0, 0.0]];
    let mut out = [[0.0_f64; 3]; 3];
    for a in 0..3 {
        for b in 0..3 {
            let mut s = 0.0;
            for i in 0..3 {
                for j in 0..3 {
                    s += r[i][a] * i_leg.m[i][j] * r[j][b];
                }
            }
            out[a][b] = s;
        }
    }
    Mat3 { m: out }
}

/// Outer product/cross conversion for vectors in v4 local.
pub fn v4_vec_array(v: Vec3) -> [f64; 3] {
    [v.x, v.y, v.z]
}

pub fn frustum_volume(r_b: f64, r_t: f64, h: f64) -> f64 {
    std::f64::consts::PI * h / 3.0 * (r_b * r_b + r_b * r_t + r_t * r_t)
}

pub fn frustum_slant(r_b: f64, r_t: f64, h: f64) -> f64 {
    (h * h + (r_b - r_t) * (r_b - r_t)).sqrt()
}

#[derive(Clone, Copy, Debug)]
pub struct TankProps {
    pub wall_t_m: f64,
    pub dry_mass_kg: f64,
    pub capacity_kg: f64,
    pub inner_volume_m3: f64,
}

pub fn tank_props(r_b: f64, r_t: f64, h: f64) -> TankProps {
    let rmax = r_b.max(r_t);
    let wall_t = TANK_MIN_WALL_M.max(TANK_DESIGN_PRESSURE_PA * rmax / TANK_ALLOWABLE_PA);
    let side_area = std::f64::consts::PI * (r_b + r_t) * frustum_slant(r_b, r_t, h);
    let end_area = std::f64::consts::PI * (r_b * r_b + r_t * r_t);
    let vol = side_area * wall_t + end_area * wall_t * TANK_CAP_FACTOR;
    let dry = TANK_STEEL_DENSITY * vol * TANK_ATTACHMENT_FACTOR;
    let rb_in = (r_b - wall_t).max(0.0);
    let rt_in = (r_t - wall_t).max(0.0);
    let h_in = (h - 2.0 * wall_t * TANK_CAP_FACTOR).max(0.0);
    let inner_volume = frustum_volume(rb_in, rt_in, h_in);
    TankProps { wall_t_m: wall_t, dry_mass_kg: dry, capacity_kg: inner_volume * TANK_PROPELLANT_DENSITY, inner_volume_m3: inner_volume }
}

pub fn ctrl_dry_mass(r_b: f64, r_t: f64, h: f64) -> f64 {
    let side_area = std::f64::consts::PI * (r_b + r_t) * frustum_slant(r_b, r_t, h);
    let end_area = std::f64::consts::PI * (r_b * r_b + r_t * r_t);
    let vol = side_area * CTRL_MIN_WALL_M + end_area * CTRL_CAP_M;
    CTRL_AVIONICS_MASS_KG + TANK_STEEL_DENSITY * vol * CTRL_STIFFENER_FACTOR
}

pub fn engine_divergence_eta(nozzle_length_m: f64, exit_radius_m: f64, area_ratio: f64) -> f64 {
    if nozzle_length_m <= 0.0 || exit_radius_m <= 0.0 || area_ratio <= 1.0 {
        return 1.0;
    }
    let r_t = exit_radius_m / area_ratio.sqrt();
    let alpha = ((exit_radius_m - r_t).max(0.0) / nozzle_length_m).atan();
    (1.0 + alpha.cos()) * 0.5
}

pub fn engine_nozzle_mass(nozzle_length_m: f64, exit_radius_m: f64) -> f64 {
    ENGINE_BELL_MASS_REF_KG
        * (exit_radius_m / ENGINE_EXIT_RADIUS_REF_M).powi(2)
        * (nozzle_length_m / ENGINE_NOZZLE_LENGTH_REF_M).max(0.05)
}

/// Effective engine geometry in v4 part-local coordinates (+Y up, part center origin).
#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct EngineGeometryInfo {
    pub base_height_m: f64,
    pub pivot_offset_m: f64,
    pub nozzle_length_m: f64,
    pub nozzle_exit_radius_m: f64,
    pub nozzle_throat_radius_m: f64,
    pub height_m: f64,
    pub pivot_local_m: [f64; 3],
    pub nozzle_exit_static_local_m: [f64; 3],
    pub fixed_mass_kg: f64,
    pub bell_mass_kg: f64,
    pub divergence_efficiency: f64,
}
