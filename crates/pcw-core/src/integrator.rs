//! ODE integrators (RK4, Dormand–Prince 5(4)) and analytic two-body Kepler propagation.

use crate::math::Vec3;

pub fn rk4_step<F>(f: &mut F, t: f64, y: &[f64], dt: f64) -> Vec<f64>
where
    F: FnMut(f64, &[f64]) -> Vec<f64>,
{
    let n = y.len();
    let k1 = f(t, y);
    let y2: Vec<f64> = (0..n).map(|i| y[i] + 0.5 * dt * k1[i]).collect();
    let k2 = f(t + 0.5 * dt, &y2);
    let y3: Vec<f64> = (0..n).map(|i| y[i] + 0.5 * dt * k2[i]).collect();
    let k3 = f(t + 0.5 * dt, &y3);
    let y4: Vec<f64> = (0..n).map(|i| y[i] + dt * k3[i]).collect();
    let k4 = f(t + dt, &y4);
    (0..n)
        .map(|i| y[i] + dt / 6.0 * (k1[i] + 2.0 * k2[i] + 2.0 * k3[i] + k4[i]))
        .collect()
}

pub struct OdeSolution {
    pub y: Vec<f64>,
    pub steps: u64,
    pub rejected: u64,
}

/// Adaptive Dormand–Prince 5(4) integration from t0 to t1. Deterministic step-size controller.
pub fn dopri5_integrate<F>(
    f: &mut F,
    t0: f64,
    t1: f64,
    y0: &[f64],
    rtol: f64,
    atol: f64,
    initial_step: f64,
) -> Result<OdeSolution, String>
where
    F: FnMut(f64, &[f64]) -> Vec<f64>,
{
    let n = y0.len();
    let mut t = t0;
    let mut y = y0.to_vec();
    let mut h = initial_step.abs().max(1e-12).min((t1 - t0).abs().max(1e-12));
    if t1 <= t0 {
        return Ok(OdeSolution {
            y,
            steps: 0,
            rejected: 0,
        });
    }
    let mut steps = 0u64;
    let mut rejected = 0u64;
    let mut last_rejected = false;
    let max_steps = 5_000_000u64;

    while t < t1 {
        if steps + rejected > max_steps {
            return Err("dopri5 exceeded max steps".to_string());
        }
        let remaining = t1 - t;
        let mut h_try = h.min(remaining);
        let hit_end = h_try >= remaining * (1.0 - 1e-12);
        if hit_end {
            h_try = remaining;
        }

        let k1 = f(t, &y);
        let mut ytmp: Vec<f64> = (0..n).map(|i| y[i] + h_try * (0.2 * k1[i])).collect();
        let k2 = f(t + 0.2 * h_try, &ytmp);
        ytmp = (0..n)
            .map(|i| {
                y[i] + h_try
                    * ((3.0 / 40.0) * k1[i] + (9.0 / 40.0) * k2[i])
            })
            .collect();
        let k3 = f(t + 0.3 * h_try, &ytmp);
        ytmp = (0..n)
            .map(|i| {
                y[i] + h_try
                    * ((44.0 / 45.0) * k1[i] - (56.0 / 15.0) * k2[i] + (32.0 / 9.0) * k3[i])
            })
            .collect();
        let k4 = f(t + 0.8 * h_try, &ytmp);
        ytmp = (0..n)
            .map(|i| {
                y[i] + h_try
                    * ((19372.0 / 6561.0) * k1[i] - (25360.0 / 2187.0) * k2[i]
                        + (64448.0 / 6561.0) * k3[i]
                        - (212.0 / 729.0) * k4[i])
            })
            .collect();
        let k5 = f(t + (8.0 / 9.0) * h_try, &ytmp);
        ytmp = (0..n)
            .map(|i| {
                y[i] + h_try
                    * ((9017.0 / 3168.0) * k1[i] - (355.0 / 33.0) * k2[i]
                        + (46732.0 / 5247.0) * k3[i]
                        + (49.0 / 176.0) * k4[i]
                        - (5103.0 / 18656.0) * k5[i])
            })
            .collect();
        let k6 = f(t + h_try, &ytmp);
        let y_new: Vec<f64> = (0..n)
            .map(|i| {
                y[i] + h_try
                    * ((35.0 / 384.0) * k1[i]
                        + (500.0 / 1113.0) * k3[i]
                        + (125.0 / 192.0) * k4[i]
                        - (2187.0 / 6784.0) * k5[i]
                        + (11.0 / 84.0) * k6[i])
            })
            .collect();
        let k7 = f(t + h_try, &y_new);

        // error estimate (5th minus 4th order)
        let mut err_sq = 0.0;
        for i in 0..n {
            let e = h_try
                * ((35.0 / 384.0 - 5179.0 / 57600.0) * k1[i]
                    + (500.0 / 1113.0 - 7571.0 / 16695.0) * k3[i]
                    + (125.0 / 192.0 - 393.0 / 640.0) * k4[i]
                    + (-2187.0 / 6784.0 + 92097.0 / 339200.0) * k5[i]
                    + (11.0 / 84.0 - 187.0 / 2100.0) * k6[i]
                    - (1.0 / 40.0) * k7[i]);
            let sc = atol + rtol * y[i].abs().max(y_new[i].abs());
            err_sq += (e / sc) * (e / sc);
        }
        let err = (err_sq / n as f64).sqrt();
        if err <= 1.0 || h_try <= 1e-12 {
            t += h_try;
            y = y_new;
            steps += 1;
            let factor = if err == 0.0 {
                5.0
            } else {
                (0.9 * err.powf(-0.2)).clamp(0.2, 5.0)
            };
            h = h_try * if last_rejected { factor.min(1.0) } else { factor };
            last_rejected = false;
        } else {
            rejected += 1;
            let factor = (0.9 * err.powf(-0.2)).clamp(0.1, 0.5);
            h = h_try * factor;
            last_rejected = true;
        }
    }
    Ok(OdeSolution { y, steps, rejected })
}

/// Analytic two-body Kepler propagation for elliptic orbits (e < 1).
/// Returns (position, velocity) at `dt` seconds after the input state.
pub fn kepler_propagate(r0: Vec3, v0: Vec3, mu: f64, dt: f64) -> Result<(Vec3, Vec3), String> {
    let r0n = r0.norm();
    if r0n <= 0.0 || mu <= 0.0 {
        return Err("invalid state for kepler propagation".to_string());
    }
    let v2 = v0.norm_sq();
    let energy = 0.5 * v2 - mu / r0n;
    if energy >= 0.0 {
        return Err("kepler_propagate only supports elliptic (bound) orbits".to_string());
    }
    let a = -mu / (2.0 * energy);
    let h = r0.cross(v0);
    let h_mag = h.norm();
    if h_mag < 1e-12 {
        return Err("degenerate radial orbit".to_string());
    }
    let e_vec = (r0 * (v2 - mu / r0n) - v0 * r0.dot(v0)) / mu;
    let e = e_vec.norm();
    if e >= 1.0 {
        return Err("eccentricity >= 1".to_string());
    }
    let h_hat = h / h_mag;
    let p_hat = if e > 1e-12 {
        e_vec / e
    } else {
        r0 / r0n
    };
    let q_hat = h_hat.cross(p_hat);

    let rv = r0.dot(v0);
    let (e_sin_e, e_cos_e) = if e > 1e-12 {
        ((rv) / (mu * a).sqrt(), 1.0 - r0n / a)
    } else {
        (0.0, 0.0)
    };
    let e0 = e_sin_e.atan2(e_cos_e);
    let m0 = e0 - e * e0.sin();
    let n = (mu / (a * a * a)).sqrt();
    let m = m0 + n * dt;

    // Solve Kepler's equation E - e sin E = M by Newton iteration.
    let mut ecc_anom = if e < 0.8 { m } else { std::f64::consts::PI };
    for _ in 0..64 {
        let fval = ecc_anom - e * ecc_anom.sin() - m;
        let fp = 1.0 - e * ecc_anom.cos();
        let step = fval / fp;
        ecc_anom -= step;
        if step.abs() < 1e-15 {
            break;
        }
    }
    let cos_e = ecc_anom.cos();
    let sin_e = ecc_anom.sin();
    let sqrt_1me2 = (1.0 - e * e).sqrt();
    let r = p_hat * (a * (cos_e - e)) + q_hat * (a * sqrt_1me2 * sin_e);
    let r_mag = a * (1.0 - e * cos_e);
    let v = p_hat * (-(mu * a).sqrt() / r_mag * sin_e)
        + q_hat * ((mu * a).sqrt() / r_mag * sqrt_1me2 * cos_e);
    Ok((r, v))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rk4_harmonic_accuracy() {
        // y'' = -y, y(0)=(1,0) -> (cos t, -sin t)
        let mut f = |_t: f64, y: &[f64]| vec![y[1], -y[0]];
        let mut y = vec![1.0, 0.0];
        let dt = 0.001;
        let steps = 6283; // ~2π
        for i in 0..steps {
            y = rk4_step(&mut f, i as f64 * dt, &y, dt);
        }
        let t = steps as f64 * dt;
        assert!((y[0] - t.cos()).abs() < 1e-9);
        assert!((y[1] + t.sin()).abs() < 1e-9);
    }

    #[test]
    fn dopri5_harmonic() {
        let mut f = |_t: f64, y: &[f64]| vec![y[1], -y[0]];
        let sol = dopri5_integrate(
            &mut f,
            0.0,
            std::f64::consts::TAU,
            &[1.0, 0.0],
            1e-10,
            1e-12,
            0.1,
        )
        .unwrap();
        assert!((sol.y[0] - 1.0).abs() < 1e-8);
        assert!(sol.y[1].abs() < 1e-8);
    }

    #[test]
    fn kepler_circular_period() {
        let mu = 3.986004418e14;
        let r0 = Vec3::new(6.771e6, 0.0, 0.0);
        let period = 2.0 * std::f64::consts::PI * (r0.norm().powi(3) / mu).sqrt();
        let v_circ = (mu / r0.norm()).sqrt();
        let v0 = Vec3::new(0.0, v_circ, 0.0);
        let (r, v) = kepler_propagate(r0, v0, mu, period).unwrap();
        assert!((r - r0).norm() < 1e-3);
        assert!((v - v0).norm() < 1e-6);
        let (r2, _) = kepler_propagate(r0, v0, mu, period * 0.25).unwrap();
        assert!((r2.norm() - r0.norm()).abs() < 1e-6);
        assert!(r2.y > 6.7e6);
    }
}