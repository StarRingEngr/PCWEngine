//! Reference frame tree: hierarchical inertial frames, SOI resolution and transforms.
//!
//! Frames are translation-only inertial frames (no frame rotation in the initial version).
//! Relative orientation between frames is therefore identity; transforms are exact offsets.

use crate::math::Vec3;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub type FrameId = u32;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FrameNode {
    pub id: FrameId,
    pub name: String,
    /// "root" | "star" | "planet" | "moon" | "barycenter" | "custom"
    pub kind: String,
    pub parent: Option<FrameId>,
    pub children: Vec<FrameId>,
    /// Gravitational parameter GM (m^3/s^2).
    pub mu: f64,
    /// Mean body radius (m). 0 for massless / barycenter nodes.
    pub radius: f64,
    /// Sphere-of-influence radius measured in the parent frame (m). 0 disables SOI capture.
    pub soi_radius: f64,
    /// Origin position relative to the parent frame origin (m).
    pub pos: Vec3,
    /// Origin velocity relative to the parent frame (m/s).
    pub vel: Vec3,
    /// Body rotation rate about the +Z axis (rad/s), used by atmosphere/ocean/ground co-rotation.
    pub rotation_rate: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FrameGraph {
    pub nodes: BTreeMap<FrameId, FrameNode>,
    pub root: FrameId,
    next_id: FrameId,
}

impl FrameGraph {
    pub fn new(root_name: &str) -> Self {
        let mut nodes = BTreeMap::new();
        nodes.insert(
            0,
            FrameNode {
                id: 0,
                name: root_name.to_string(),
                kind: "root".to_string(),
                parent: None,
                children: Vec::new(),
                mu: 0.0,
                radius: 0.0,
                soi_radius: 0.0,
                pos: Vec3::ZERO,
                vel: Vec3::ZERO,
                rotation_rate: 0.0,
            },
        );
        Self {
            nodes,
            root: 0,
            next_id: 1,
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_body(
        &mut self,
        parent: FrameId,
        name: &str,
        kind: &str,
        mu: f64,
        radius: f64,
        soi_radius: f64,
        pos: Vec3,
        vel: Vec3,
        rotation_rate: f64,
    ) -> Result<FrameId, String> {
        if !self.nodes.contains_key(&parent) {
            return Err(format!("parent frame {parent} does not exist"));
        }
        if self.nodes.values().any(|n| n.name == name) {
            return Err(format!("duplicate frame name '{name}'"));
        }
        if mu < 0.0 || radius < 0.0 || soi_radius < 0.0 {
            return Err(format!("frame '{name}' has negative physical parameter"));
        }
        let id = self.next_id;
        self.next_id += 1;
        self.nodes.insert(
            id,
            FrameNode {
                id,
                name: name.to_string(),
                kind: kind.to_string(),
                parent: Some(parent),
                children: Vec::new(),
                mu,
                radius,
                soi_radius,
                pos,
                vel,
                rotation_rate,
            },
        );
        self.nodes.get_mut(&parent).unwrap().children.push(id);
        Ok(id)
    }

    /// Set the root's own gravitational parameter (e.g. galaxy/Sun-centered root).
    pub fn set_root_gravity(&mut self, mu: f64) {
        if let Some(root) = self.nodes.get_mut(&self.root) {
            root.mu = mu;
        }
    }

    pub fn get(&self, id: FrameId) -> Result<&FrameNode, String> {
        self.nodes
            .get(&id)
            .ok_or_else(|| format!("frame {id} does not exist"))
    }

    pub fn find_by_name(&self, name: &str) -> Option<FrameId> {
        self.nodes.values().find(|n| n.name == name).map(|n| n.id)
    }

    /// Origin position and velocity of `id` expressed in the root frame.
    pub fn origin_in_root(&self, id: FrameId) -> (Vec3, Vec3) {
        let mut p = Vec3::ZERO;
        let mut v = Vec3::ZERO;
        let mut cur = Some(id);
        let mut guard = 0;
        while let Some(f) = cur {
            guard += 1;
            if guard > 10_000 {
                break;
            }
            match self.nodes.get(&f) {
                Some(n) => {
                    p += n.pos;
                    v += n.vel;
                    cur = n.parent;
                }
                None => break,
            }
        }
        (p, v)
    }

    /// Origin of `frame` expressed in `ancestor` coordinates. Returns error when not an ancestor.
    pub fn origin_in(&self, frame: FrameId, ancestor: FrameId) -> Result<(Vec3, Vec3), String> {
        if frame == ancestor {
            return Ok((Vec3::ZERO, Vec3::ZERO));
        }
        let mut p = Vec3::ZERO;
        let mut v = Vec3::ZERO;
        let mut cur = frame;
        let mut guard = 0;
        loop {
            guard += 1;
            if guard > 10_000 {
                return Err("frame cycle detected".to_string());
            }
            let node = self.get(cur)?;
            p += node.pos;
            v += node.vel;
            match node.parent {
                Some(parent) => {
                    if parent == ancestor {
                        return Ok((p, v));
                    }
                    cur = parent;
                }
                None => return Err(format!("frame {ancestor} is not an ancestor of frame {frame}")),
            }
        }
    }

    /// Convert position/velocity from frame `from` to frame `to` (both measured in their own
    /// inertial frame axes, origin at the frame origin).
    pub fn transform_state(&self, from: FrameId, to: FrameId, pos: Vec3, vel: Vec3) -> (Vec3, Vec3) {
        if from == to {
            return (pos, vel);
        }
        let (pf, vf) = self.origin_in_root(from);
        let (pt, vt) = self.origin_in_root(to);
        (pos + pf - pt, vel + vf - vt)
    }

    /// Nearest body with gravity starting at `frame` (the frame itself if it has mu > 0).
    pub fn central_body(&self, frame: FrameId) -> Option<FrameId> {
        let mut cur = Some(frame);
        let mut guard = 0;
        while let Some(id) = cur {
            guard += 1;
            if guard > 10_000 {
                break;
            }
            let n = self.nodes.get(&id)?;
            if n.mu > 0.0 {
                return Some(id);
            }
            cur = n.parent;
        }
        None
    }

    /// Two-body (patched-conic) gravity from the central body only.
    pub fn gravity_two_body(&self, frame: FrameId, pos: Vec3) -> Vec3 {
        match self.central_body(frame) {
            Some(c) => {
                let cn = &self.nodes[&c];
                let r = if c == frame {
                    pos
                } else {
                    pos + self.origin_in(frame, c).map(|x| x.0).unwrap_or(Vec3::ZERO)
                };
                let r2 = r.norm_sq();
                if r2 < 1e-6 {
                    return Vec3::ZERO;
                }
                let inv_r3 = 1.0 / (r2 * r2.sqrt());
                r * (-cn.mu * inv_r3)
            }
            None => Vec3::ZERO,
        }
    }

    /// N-body / perturbed two-body acceleration: direct attraction of every gravitating body plus
    /// the indirect (free-fall) term of the current frame origin. Deterministic body order (BTreeMap).
    pub fn gravity_all(&self, frame: FrameId, pos: Vec3) -> Vec3 {
        let (of, _) = self.origin_in_root(frame);
        let mut acc = Vec3::ZERO;
        for node in self.nodes.values() {
            if node.mu <= 0.0 {
                continue;
            }
            if node.id == frame {
                let r2 = pos.norm_sq();
                if r2 > 1e-6 {
                    acc += pos * (-node.mu / (r2 * r2.sqrt()));
                }
                continue;
            }
            let (oi, _) = self.origin_in_root(node.id);
            let r_direct = oi - (of + pos);
            let r_indirect = oi - of;
            let d2 = r_direct.norm_sq();
            let i2 = r_indirect.norm_sq();
            if d2 > 1e-6 {
                acc += r_direct * (node.mu / (d2 * d2.sqrt()));
            }
            if i2 > 1e-6 {
                acc -= r_indirect * (node.mu / (i2 * i2.sqrt()));
            }
        }
        acc
    }

    /// Resolve which frame should dominate an object currently in `frame` at physical position
    /// `pos` (relative to that frame's origin), using spherical SOI radii. Returns the new frame
    /// and the position expressed in it.
    pub fn resolve_soi(&self, frame: FrameId, pos: Vec3) -> (FrameId, Vec3) {
        let mut f = frame;
        let mut p = pos;
        let mut guard = 0;
        loop {
            guard += 1;
            if guard > 10_000 {
                break;
            }
            let node = match self.nodes.get(&f) {
                Some(n) => n.clone(),
                None => break,
            };
            // Ascend when outside the current SOI.
            if let Some(parent) = node.parent {
                if node.soi_radius > 0.0 && p.norm() > node.soi_radius {
                    p += node.pos;
                    f = parent;
                    continue;
                }
            }
            // Descend into the first child SOI containing the point.
            let mut descended = false;
            for cid in &node.children {
                if let Some(cn) = self.nodes.get(cid) {
                    if cn.soi_radius > 0.0 {
                        let r = p - cn.pos;
                        if r.norm() <= cn.soi_radius {
                            f = *cid;
                            p = r;
                            descended = true;
                            break;
                        }
                    }
                }
            }
            if descended {
                continue;
            }
            break;
        }
        (f, p)
    }

    pub fn validate(&self) -> Result<(), String> {
        if !self.nodes.contains_key(&self.root) {
            return Err("root frame missing".to_string());
        }
        for n in self.nodes.values() {
            if !n.mu.is_finite()
                || !n.radius.is_finite()
                || !n.soi_radius.is_finite()
                || !n.pos.is_finite()
                || !n.vel.is_finite()
            {
                return Err(format!("frame '{}' contains non-finite values", n.name));
            }
            if let Some(p) = n.parent {
                if !self.nodes.contains_key(&p) {
                    return Err(format!("frame '{}' references missing parent {p}", n.name));
                }
            }
            // detect cycles
            let mut cur = Some(n.id);
            let mut steps = 0;
            while let Some(id) = cur {
                steps += 1;
                if steps > 10_000 {
                    return Err(format!("frame '{}' participates in a cycle", n.name));
                }
                cur = self.nodes.get(&id).and_then(|x| x.parent);
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn earth_moon() -> (FrameGraph, FrameId, FrameId) {
        let mut fg = FrameGraph::new("SSB");
        let earth = fg
            .add_body(
                0,
                "Earth",
                "planet",
                3.986004418e14,
                6.371e6,
                9.24e8,
                Vec3::new(1.496e11, 0.0, 0.0),
                Vec3::new(0.0, 29780.0, 0.0),
                7.2921159e-5,
            )
            .unwrap();
        let moon = fg
            .add_body(
                earth,
                "Moon",
                "moon",
                4.9028e12,
                1.737e6,
                6.6e7,
                Vec3::new(3.844e8, 0.0, 0.0),
                Vec3::new(0.0, 1022.0, 0.0),
                2.66e-6,
            )
            .unwrap();
        (fg, earth, moon)
    }

    #[test]
    fn transform_roundtrip() {
        let (fg, earth, moon) = earth_moon();
        let p = Vec3::new(1.0e8, 2.0e7, 3.0e6);
        let (pe, ve) = fg.transform_state(moon, earth, p, Vec3::new(10.0, 20.0, 0.0));
        let (pm, vm) = fg.transform_state(earth, moon, pe, ve);
        assert!((pm - p).norm() < 1e-6);
        assert!((vm - Vec3::new(10.0, 20.0, 0.0)).norm() < 1e-9);
    }

    #[test]
    fn soi_switches_at_boundary_and_stays_continuous() {
        let (fg, earth, moon) = earth_moon();
        // just outside Moon SOI, heading inward
        let p_out = Vec3::new(fg.get(moon).unwrap().pos.x + 6.7e7, 0.0, 0.0);
        let (f, pf) = fg.resolve_soi(earth, p_out);
        assert_eq!(f, earth);
        assert!((pf - p_out).norm() < 1e-9);
        // just inside Moon SOI
        let p_in = Vec3::new(fg.get(moon).unwrap().pos.x + 6.5e7, 0.0, 0.0);
        let (f2, pf2) = fg.resolve_soi(earth, p_in);
        assert_eq!(f2, moon);
        // position expressed in Moon frame equals p_in - moon.pos
        assert!((pf2 - (p_in - fg.get(moon).unwrap().pos)).norm() < 1e-9);
        // transform to root is continuous
        let (pr_before, _) = fg.transform_state(earth, 0, p_in, Vec3::ZERO);
        let (pr_after, _) = fg.transform_state(moon, 0, pf2, Vec3::ZERO);
        assert!((pr_before - pr_after).norm() < 1e-3);
        // far from Earth -> ascend to root
        let far = Vec3::new(2.0e9, 0.0, 0.0);
        let (f3, _) = fg.resolve_soi(earth, far);
        assert_eq!(f3, 0);
    }

    #[test]
    fn two_body_gravity_magnitude() {
        let (fg, earth, _) = earth_moon();
        let r = Vec3::new(6.771e6, 0.0, 0.0);
        let a = fg.gravity_two_body(earth, r);
        let gm = 3.986004418e14;
        let expect = gm / (6.771e6_f64 * 6.771e6);
        assert!((a.norm() - expect).abs() / expect < 1e-12);
        assert!(a.x < 0.0);
    }
}