//! Physical constants and relativistic helpers (speed limit + proper-time dilation interface).

use crate::math::Vec3;

/// Speed of light in vacuum (m/s).
pub const C: f64 = 299_792_458.0;
/// Standard gravity (m/s²).
pub const G0: f64 = 9.80665;
/// Clamp target strictly below c to keep v < c a hard invariant.
pub const C_LIMIT: f64 = C * (1.0 - 1.0e-12);

/// If |v| reaches the hard limit, return the clamped velocity (strictly below c).
pub fn clamp_speed(v: Vec3) -> Option<Vec3> {
    let speed = v.norm();
    if speed >= C_LIMIT {
        Some(v * (C_LIMIT / speed))
    } else {
        None
    }
}

/// Single-player proper-time rate dτ/dt from weak-field gravity + special relativity:
/// dτ/dt = sqrt(1 - 2GM/(r c²) - v²/c²).
/// Multiplayer mode does not call this (time effects disabled; only speed limit applies).
pub fn time_dilation_factor(mu: f64, r: f64, speed: f64) -> f64 {
    let mut x = 0.0;
    if mu > 0.0 && r > 0.0 && r.is_finite() {
        x += 2.0 * mu / (r * C * C);
    }
    let beta = speed / C;
    x += beta * beta;
    if x >= 1.0 {
        0.0
    } else {
        (1.0 - x).sqrt()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn speed_clamp_below_c() {
        let v = Vec3::new(1.5 * C, 0.0, 0.0);
        let c = clamp_speed(v).unwrap();
        assert!(c.norm() < C);
        assert!(clamp_speed(Vec3::new(1000.0, 0.0, 0.0)).is_none());
    }

    #[test]
    fn dilation_near_one_for_orbital_speeds() {
        let mu: f64 = 3.986004418e14;
        let r: f64 = 6.771e6;
        let v: f64 = (mu / r).sqrt();
        let f = time_dilation_factor(mu, r, v);
        // ~1 - 1e-9 for LEO (gravitational + kinematic)
        assert!(f > 0.99999999 && f < 1.0);
        assert!((f - 1.0).abs() > 1e-10);
    }
}