//! Builder data model: Part + Attachment Graph + Assembly, mass-property aggregation,
//! resource flow graph and procedural part descriptors.

use crate::domain::propulsion::{EngineKind, EngineSpec};
use crate::math::{Mat3, Vec3};
use crate::state::ResourceState;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PartResourceDef {
    pub capacity: f64,
    pub density: f64,
    #[serde(default = "one")]
    pub fill: f64,
}

fn one() -> f64 {
    1.0
}
fn default_break_force() -> f64 {
    5.0e5
}
fn default_stiffness() -> f64 {
    1.0e8
}

/// Definition (archetype) of a part.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PartDef {
    pub id: String,
    pub name: String,
    pub category: String,
    /// Structural dry mass (kg), excluding resources.
    pub dry_mass: f64,
    /// Bounding box (m) used for a solid-box inertia approximation in part-local axes.
    pub size: Vec3,
    #[serde(default)]
    pub resources: BTreeMap<String, PartResourceDef>,
    #[serde(default)]
    pub engine: Option<EngineSpec>,
    /// Strength of the joint attaching this part to its parent (N).
    #[serde(default = "default_break_force")]
    pub break_force: f64,
    /// Joint stiffness (N/m).
    #[serde(default = "default_stiffness")]
    pub stiffness: f64,
    /// Optional provenance / metadata (e.g. "source": "procedural", "precision": "parametric").
    #[serde(default)]
    pub metadata: BTreeMap<String, String>,
}

impl PartDef {
    /// Procedural part descriptor generator (for AI / tools).
    pub fn procedural(
        id: &str,
        dry_mass: f64,
        size: Vec3,
        resources: BTreeMap<String, PartResourceDef>,
        engine: Option<EngineSpec>,
        break_force: f64,
    ) -> PartDef {
        let mut metadata = BTreeMap::new();
        metadata.insert("source".to_string(), "procedural".to_string());
        PartDef {
            id: id.to_string(),
            name: id.to_string(),
            category: "procedural".to_string(),
            dry_mass,
            size,
            resources,
            engine,
            break_force,
            stiffness: default_stiffness(),
            metadata,
        }
    }

    pub fn dry_mass_valid(&self) -> bool {
        self.dry_mass.is_finite()
            && self.dry_mass > 0.0
            && self.size.x > 0.0
            && self.size.y > 0.0
            && self.size.z > 0.0
    }

    /// Solid-box principal inertia of this part (kg·m²) in part-local axes.
    pub fn own_inertia(&self, mass: f64) -> Mat3 {
        let ix = mass / 12.0 * (self.size.y * self.size.y + self.size.z * self.size.z);
        let iy = mass / 12.0 * (self.size.x * self.size.x + self.size.z * self.size.z);
        let iz = mass / 12.0 * (self.size.x * self.size.x + self.size.y * self.size.y);
        Mat3::from_diag(Vec3::new(ix, iy, iz))
    }
}

/// One placed part in an attachment graph. `parent` indexes into the placement list.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PartPlacement {
    pub def: String,
    #[serde(default)]
    pub pos: Vec3,
    #[serde(default = "one")]
    pub fill: f64,
    #[serde(default)]
    pub parent: Option<usize>,
}

impl PartPlacement {
    pub fn new(def: &str, pos: Vec3, fill: f64, parent: Option<usize>) -> Self {
        Self {
            def: def.to_string(),
            pos,
            fill,
            parent,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AssemblyPart {
    pub uid: u32,
    pub def: String,
    pub name: String,
    pub category: String,
    /// Position relative to assembly centre of mass, in assembly body axes.
    pub pos_local: Vec3,
    pub dry_mass: f64,
    /// Current part mass = dry_mass + resource mass.
    pub mass: f64,
    pub own_inertia: Mat3,
    pub resources: BTreeMap<String, ResourceState>,
    pub engine: Option<EngineSpec>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Joint {
    pub a: u32,
    pub b: u32,
    pub break_force: f64,
    pub stiffness: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FlowLink {
    pub a: u32,
    pub b: u32,
    pub resources: Vec<String>,
}

/// Result of aggregating a part graph: what the core consumes as an assembled entity.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Assembly {
    pub parts: Vec<AssemblyPart>,
    pub joints: Vec<Joint>,
    /// Resource flow graph: an edge per joint listing the shared resource kinds that can flow.
    pub flow: Vec<FlowLink>,
    pub total_mass: f64,
    pub dry_mass: f64,
    pub com_local: Vec3,
    pub inertia: Mat3,
    pub total_resources: BTreeMap<String, ResourceState>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct PartCatalog {
    pub parts: BTreeMap<String, PartDef>,
}

impl PartCatalog {
    pub fn builtin() -> Self {
        let mut c = PartCatalog::default();
        let add = |c: &mut PartCatalog, d: PartDef| {
            c.parts.insert(d.id.clone(), d);
        };
        let props = |cap: f64| {
            let mut m = BTreeMap::new();
            m.insert(
                "propellant".to_string(),
                PartResourceDef {
                    capacity: cap,
                    density: 1.0,
                    fill: 1.0,
                },
            );
            m
        };
        add(
            &mut c,
            PartDef {
                id: "probe_core".into(),
                name: "Probe Core".into(),
                category: "command".into(),
                dry_mass: 200.0,
                size: Vec3::new(1.0, 1.0, 1.0),
                resources: BTreeMap::new(),
                engine: None,
                break_force: 2.0e5,
                stiffness: 1.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "capsule_mk1".into(),
                name: "Capsule Mk1".into(),
                category: "command".into(),
                dry_mass: 1500.0,
                size: Vec3::new(2.5, 2.5, 3.0),
                resources: {
                    let mut m = props(240.0);
                    m.insert(
                        "power".into(),
                        PartResourceDef {
                            capacity: 3.6e6,
                            density: 0.0,
                            fill: 1.0,
                        },
                    );
                    m
                },
                engine: None,
                break_force: 5.0e5,
                stiffness: 1.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "fuel_tank_small".into(),
                name: "Fuel Tank S".into(),
                category: "fuel".into(),
                dry_mass: 120.0,
                size: Vec3::new(1.2, 1.2, 1.6),
                resources: props(900.0),
                engine: None,
                break_force: 3.0e5,
                stiffness: 1.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "fuel_tank_large".into(),
                name: "Fuel Tank L".into(),
                category: "fuel".into(),
                dry_mass: 450.0,
                size: Vec3::new(2.4, 2.4, 4.0),
                resources: props(3600.0),
                engine: None,
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_chem_m".into(),
                name: "Liquid Engine M".into(),
                category: "engine".into(),
                dry_mass: 300.0,
                size: Vec3::new(1.0, 1.0, 1.4),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::Chemical,
                    name: "Chem-M".into(),
                    thrust_vac: 60_000.0,
                    isp_vac: 345.0,
                    propellant: "propellant".into(),
                    power_draw_w: 0.0,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    metadata: BTreeMap::new(),
                }),
                break_force: 4.0e5,
                stiffness: 1.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_chem_l".into(),
                name: "Liquid Engine L".into(),
                category: "engine".into(),
                dry_mass: 700.0,
                size: Vec3::new(1.5, 1.5, 2.0),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::Chemical,
                    name: "Chem-L".into(),
                    thrust_vac: 215_000.0,
                    isp_vac: 320.0,
                    propellant: "propellant".into(),
                    power_draw_w: 0.0,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    metadata: BTreeMap::new(),
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_electric".into(),
                name: "Ion Thruster".into(),
                category: "engine".into(),
                dry_mass: 80.0,
                size: Vec3::new(0.5, 0.5, 0.6),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::Electric,
                    name: "Ion-1".into(),
                    thrust_vac: 0.5,
                    isp_vac: 3000.0,
                    propellant: "xenon".into(),
                    power_draw_w: 15_000.0,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    metadata: BTreeMap::new(),
                }),
                break_force: 1.0e5,
                stiffness: 5.0e7,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_ntp".into(),
                name: "NTR Solid Core (parametric)".into(),
                category: "engine".into(),
                dry_mass: 2500.0,
                size: Vec3::new(1.8, 1.8, 3.0),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::Ntp,
                    name: "NTP-1".into(),
                    thrust_vac: 160_000.0,
                    isp_vac: 900.0,
                    propellant: "propellant".into(),
                    power_draw_w: 0.0,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    metadata: BTreeMap::new(),
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("precision".into(), "parametric".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_zpinch".into(),
                name: "Z-Pinch (parametric placeholder)".into(),
                category: "engine".into(),
                dry_mass: 4000.0,
                size: Vec3::new(2.2, 2.2, 3.5),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::ZPinch,
                    name: "ZPinch-1".into(),
                    thrust_vac: 60_000.0,
                    isp_vac: 6000.0,
                    propellant: "propellant".into(),
                    power_draw_w: 5.0e6,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    metadata: BTreeMap::new(),
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("precision".into(), "placeholder-parametric".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_ffre".into(),
                name: "FFRE (definition pending)".into(),
                category: "engine".into(),
                dry_mass: 3500.0,
                size: Vec3::new(2.0, 2.0, 3.0),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::Ffre,
                    name: "FFRE-reserved".into(),
                    thrust_vac: 0.0,
                    isp_vac: 1.0,
                    propellant: "propellant".into(),
                    power_draw_w: 0.0,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    metadata: BTreeMap::new(),
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("precision".into(), "reserved".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
            },
        );
        add(
            &mut c,
            PartDef {
                id: "battery".into(),
                name: "Battery 10 kWh".into(),
                category: "power".into(),
                dry_mass: 50.0,
                size: Vec3::new(0.6, 0.6, 0.6),
                resources: {
                    let mut m = BTreeMap::new();
                    m.insert(
                        "power".into(),
                        PartResourceDef {
                            capacity: 3.6e7,
                            density: 0.0,
                            fill: 1.0,
                        },
                    );
                    m
                },
                engine: None,
                break_force: 2.0e5,
                stiffness: 1.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "truss".into(),
                name: "Structural Truss".into(),
                category: "structure".into(),
                dry_mass: 40.0,
                size: Vec3::new(1.5, 1.5, 1.0),
                resources: BTreeMap::new(),
                engine: None,
                break_force: 1.0e6,
                stiffness: 5.0e8,
                metadata: BTreeMap::new(),
            },
        );
        add(
            &mut c,
            PartDef {
                id: "decoupler".into(),
                name: "Decoupler".into(),
                category: "structure".into(),
                dry_mass: 30.0,
                size: Vec3::new(1.2, 1.2, 0.3),
                resources: BTreeMap::new(),
                engine: None,
                break_force: 2.5e5,
                stiffness: 2.0e8,
                metadata: BTreeMap::new(),
            },
        );
        c
    }

    pub fn register(&mut self, def: PartDef) -> Result<(), String> {
        if !def.dry_mass_valid() {
            return Err(format!("part '{}' has invalid dry_mass or size", def.id));
        }
        for (k, r) in &def.resources {
            if r.capacity < 0.0 || r.density < 0.0 || !(0.0..=1.0).contains(&r.fill) {
                return Err(format!("part '{}' resource '{k}' invalid", def.id));
            }
        }
        self.parts.insert(def.id.clone(), def);
        Ok(())
    }

    pub fn get(&self, id: &str) -> Result<&PartDef, String> {
        self.parts
            .get(id)
            .ok_or_else(|| format!("unknown part definition '{id}'"))
    }
}

/// Aggregate a placement list into an Assembly (mass, COM, inertia tensor, joints, resources).
pub fn build_assembly(
    placements: &[PartPlacement],
    catalog: &PartCatalog,
) -> Result<Assembly, String> {
    if placements.is_empty() {
        return Err("assembly requires at least one part".to_string());
    }
    if placements.len() > 100_000 {
        return Err("assembly exceeds 100000 part limit".to_string());
    }
    // Validate graph first.
    for (i, p) in placements.iter().enumerate() {
        catalog.get(&p.def)?;
        if !p.fill.is_finite() || !(0.0..=1.0).contains(&p.fill) {
            return Err(format!("placement {i} has invalid fill fraction {}", p.fill));
        }
        if !p.pos.is_finite() {
            return Err(format!("placement {i} has non-finite position"));
        }
        if let Some(par) = p.parent {
            if par >= i {
                return Err(format!(
                    "placement {i} parent index {par} must precede the child (acyclic graph)"
                ));
            }
        }
    }

    // Per-part current state before recentering.
    struct RawPart {
        dry_mass: f64,
        mass: f64,
        pos: Vec3,
        resources: BTreeMap<String, ResourceState>,
        own_inertia: Mat3,
        engine: Option<EngineSpec>,
    }
    let mut raw: Vec<RawPart> = Vec::with_capacity(placements.len());
    let mut total_mass = 0.0;
    let mut weighted = Vec3::ZERO;
    for pl in placements.iter() {
        let def = catalog.get(&pl.def)?;
        let mut resources = BTreeMap::new();
        let mut res_mass = 0.0;
        for (kind, rd) in &def.resources {
            let amount = rd.capacity * pl.fill;
            res_mass += amount * rd.density;
            resources.insert(
                kind.clone(),
                ResourceState {
                    kind: kind.clone(),
                    amount,
                    capacity: rd.capacity,
                    density: rd.density,
                },
            );
        }
        let mass = def.dry_mass + res_mass;
        total_mass += mass;
        weighted += pl.pos * mass;
        raw.push(RawPart {
            dry_mass: def.dry_mass,
            mass,
            pos: pl.pos,
            resources,
            own_inertia: def.own_inertia(mass),
            engine: def.engine.clone(),
        });
    }
    let com = if total_mass > 0.0 {
        weighted / total_mass
    } else {
        Vec3::ZERO
    };

    let mut parts: Vec<AssemblyPart> = Vec::with_capacity(raw.len());
    let mut inertia = Mat3::ZERO;
    let mut total_dry = 0.0;
    let mut total_res: BTreeMap<String, ResourceState> = BTreeMap::new();
    for (i, r) in raw.into_iter().enumerate() {
        let def = catalog.get(&placements[i].def)?;
        let d = r.pos - com;
        inertia = inertia.add(&r.own_inertia);
        inertia.add_point_mass(r.mass, d);
        total_dry += r.dry_mass;
        for (kind, rs) in &r.resources {
            let agg = total_res.entry(kind.clone()).or_insert(ResourceState {
                kind: kind.clone(),
                amount: 0.0,
                capacity: 0.0,
                density: rs.density,
            });
            agg.amount += rs.amount;
            agg.capacity += rs.capacity;
        }
        parts.push(AssemblyPart {
            uid: i as u32,
            def: def.id.clone(),
            name: def.name.clone(),
            category: def.category.clone(),
            pos_local: d,
            dry_mass: r.dry_mass,
            mass: r.mass,
            own_inertia: r.own_inertia,
            resources: r.resources,
            engine: r.engine,
        });
    }

    let mut joints = Vec::new();
    let mut raw_edges: Vec<(u32, u32, f64, f64)> = Vec::new();
    for (i, pl) in placements.iter().enumerate() {
        if let Some(par) = pl.parent {
            let def = catalog.get(&pl.def)?;
            raw_edges.push((par as u32, i as u32, def.break_force, def.stiffness));
        }
    }
    for (a, b, bf, st) in raw_edges {
        joints.push(Joint {
            a,
            b,
            break_force: bf,
            stiffness: st,
        });
    }
    let flow = compute_flow_links(&parts, &joints);

    Ok(Assembly {
        parts,
        joints,
        flow,
        total_mass,
        dry_mass: total_dry,
        com_local: Vec3::ZERO,
        inertia,
        total_resources: total_res,
    })
}

fn compute_flow_links(parts: &[AssemblyPart], joints: &[Joint]) -> Vec<FlowLink> {
    let by_uid: BTreeMap<u32, &AssemblyPart> = parts.iter().map(|p| (p.uid, p)).collect();
    let mut links = Vec::new();
    for j in joints {
        if let (Some(a), Some(b)) = (by_uid.get(&j.a), by_uid.get(&j.b)) {
            let shared: Vec<String> = a
                .resources
                .keys()
                .filter(|k| b.resources.contains_key(*k))
                .cloned()
                .collect();
            links.push(FlowLink {
                a: j.a,
                b: j.b,
                resources: shared,
            });
        }
    }
    links
}

impl Assembly {
    pub fn engine_mount_and_spec(&self) -> Option<(EngineSpec, Vec3)> {
        self.parts
            .iter()
            .find(|p| p.engine.is_some())
            .map(|p| (p.engine.clone().unwrap(), p.pos_local))
    }

    pub fn part_pos(&self, uid: u32) -> Option<Vec3> {
        self.parts.iter().find(|p| p.uid == uid).map(|p| p.pos_local)
    }

    /// Build a re-centered assembly from a subset of parts and surviving joints.
    /// Coordinates stay in the same body axes but origin becomes the subset COM.
    pub fn subset(&self, keep: &BTreeSet<u32>) -> Assembly {
        let parts: Vec<&AssemblyPart> = self.parts.iter().filter(|p| keep.contains(&p.uid)).collect();
        let mut total_mass = 0.0;
        let mut weighted = Vec3::ZERO;
        for p in &parts {
            let m = current_part_mass(p);
            total_mass += m;
            weighted += p.pos_local * m;
        }
        let com = if total_mass > 0.0 {
            weighted / total_mass
        } else {
            Vec3::ZERO
        };
        let mut inertia = Mat3::ZERO;
        let mut dry = 0.0;
        let mut total_res: BTreeMap<String, ResourceState> = BTreeMap::new();
        let mut new_parts = Vec::new();
        for p in &parts {
            let m = current_part_mass(p);
            let d = p.pos_local - com;
            inertia = inertia.add(&p.own_inertia);
            inertia.add_point_mass(m, d);
            dry += p.dry_mass;
            for (k, rs) in &p.resources {
                let agg = total_res.entry(k.clone()).or_insert(ResourceState {
                    kind: k.clone(),
                    amount: 0.0,
                    capacity: 0.0,
                    density: rs.density,
                });
                agg.amount += rs.amount;
                agg.capacity += rs.capacity;
            }
            let mut np = (*p).clone();
            np.pos_local = d;
            np.mass = m;
            new_parts.push(np);
        }
        let joints: Vec<Joint> = self
            .joints
            .iter()
            .filter(|j| keep.contains(&j.a) && keep.contains(&j.b))
            .cloned()
            .collect();
        let flow = compute_flow_links(&new_parts, &joints);
        Assembly {
            parts: new_parts,
            joints,
            flow,
            total_mass,
            dry_mass: dry,
            com_local: Vec3::ZERO,
            inertia,
            total_resources: total_res,
        }
    }
}

pub fn current_part_mass(p: &AssemblyPart) -> f64 {
    p.dry_mass + p.resources.values().map(|r| r.amount.max(0.0) * r.density).sum::<f64>()
}

/// Connected components of the part graph after removing broken joints.
pub fn components(parts: &[AssemblyPart], joints: &[Joint]) -> Vec<BTreeSet<u32>> {
    let mut adj: BTreeMap<u32, Vec<u32>> = BTreeMap::new();
    for p in parts {
        adj.entry(p.uid).or_default();
    }
    for j in joints {
        adj.entry(j.a).or_default().push(j.b);
        adj.entry(j.b).or_default().push(j.a);
    }
    let mut visited: BTreeSet<u32> = BTreeSet::new();
    let mut out = Vec::new();
    for p in parts {
        if visited.contains(&p.uid) {
            continue;
        }
        let mut comp = BTreeSet::new();
        let mut stack = vec![p.uid];
        visited.insert(p.uid);
        while let Some(u) = stack.pop() {
            comp.insert(u);
            if let Some(nbrs) = adj.get(&u) {
                for &n in nbrs {
                    if visited.insert(n) {
                        stack.push(n);
                    }
                }
            }
        }
        out.push(comp);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn aggregate_rocket_mass_and_com() {
        let cat = PartCatalog::builtin();
        // capsule(1500+240) at z=0, tank(120+900) at z=2, engine(300) at z=3.2
        let placements = vec![
            PartPlacement::new("capsule_mk1", Vec3::new(0.0, 0.0, 0.0), 1.0, None),
            PartPlacement::new("fuel_tank_small", Vec3::new(0.0, 0.0, 2.0), 1.0, Some(0)),
            PartPlacement::new("engine_chem_m", Vec3::new(0.0, 0.0, 3.2), 1.0, Some(1)),
        ];
        let asm = build_assembly(&placements, &cat).unwrap();
        // capsule: 1500 + 240 propellant = 1740; tank: 120+900=1020; engine 300 => 3060
        assert!((asm.total_mass - 3060.0).abs() < 1e-9);
        assert!((asm.dry_mass - 1920.0).abs() < 1e-9);
        let expect_z = (1740.0 * 0.0 + 1020.0 * 2.0 + 300.0 * 3.2) / 3060.0;
        // sum of m_i * pos_local_i must be zero about COM
        let about: Vec3 = asm
            .parts
            .iter()
            .map(|p| p.pos_local * p.mass)
            .fold(Vec3::ZERO, |a, b| a + b);
        assert!(about.norm() < 1e-9);
        assert!((asm.inertia.m[2][2]).abs() > 0.0);
        assert!(expect_z > 0.9 && expect_z < 1.2);
        assert_eq!(asm.joints.len(), 2);
        let (eng, mount) = asm.engine_mount_and_spec().unwrap();
        assert_eq!(eng.kind, EngineKind::Chemical);
        assert!(mount.z > 0.0);
        // flow graph: tank shares propellant with nobody; links exist per joint
        assert_eq!(asm.flow.len(), 2);
    }

    #[test]
    fn subset_recenters_and_conserves_mass() {
        let cat = PartCatalog::builtin();
        let placements = vec![
            PartPlacement::new("probe_core", Vec3::ZERO, 1.0, None),
            PartPlacement::new("decoupler", Vec3::new(0.0, 0.0, 1.0), 1.0, Some(0)),
            PartPlacement::new("fuel_tank_small", Vec3::new(0.0, 0.0, 2.0), 1.0, Some(1)),
            PartPlacement::new("engine_chem_m", Vec3::new(0.0, 0.0, 3.2), 1.0, Some(2)),
        ];
        let asm = build_assembly(&placements, &cat).unwrap();
        let keep_a: BTreeSet<u32> = [0u32, 1].into_iter().collect();
        let keep_b: BTreeSet<u32> = [2u32, 3].into_iter().collect();
        let a = asm.subset(&keep_a);
        let b = asm.subset(&keep_b);
        assert!((a.total_mass + b.total_mass - asm.total_mass).abs() < 1e-9);
        let about_a: Vec3 = a.parts.iter().map(|p| p.pos_local * p.mass).fold(Vec3::ZERO, |x, y| x + y);
        assert!(about_a.norm() < 1e-9);
        // remaining joints: a has probe-decoupler, b has tank-engine
        assert_eq!(a.joints.len(), 1);
        assert_eq!(b.joints.len(), 1);
        assert!(b.engine_mount_and_spec().is_some());
    }

    #[test]
    fn rejects_bad_graph() {
        let cat = PartCatalog::builtin();
        let bad = vec![PartPlacement::new("probe_core", Vec3::ZERO, 1.0, Some(1))];
        assert!(build_assembly(&bad, &cat).is_err());
        let missing = vec![PartPlacement::new("nope", Vec3::ZERO, 1.0, None)];
        assert!(build_assembly(&missing, &cat).is_err());
    }
}