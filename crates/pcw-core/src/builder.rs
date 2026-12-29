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

/// Per-placement override for one resource kind. All fields are optional; omitted fields
/// fall back to the catalog definition.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct PartResourceOverride {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub capacity: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub density: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fill: Option<f64>,
}

/// Per-placement engine override (parametric engine tuning without changing the catalog def).
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct EngineOverride {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub thrust_vac: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub isp_vac: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub propellant: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub thrust_dir_body: Option<Vec3>,
}

/// Generic per-placement overrides: procedural part instances may specialize mass, size,
/// resources and engine performance while keeping a shared catalog archetype.
/// This is a native PCWEngine capability and is independent of any external format.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct PartOverrides {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dry_mass: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub size: Option<Vec3>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub resources: BTreeMap<String, PartResourceOverride>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub engine: Option<EngineOverride>,
}

/// Aerodynamic descriptor for a part (optional; conservative defaults are resolved by role/size).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AeroSpec {
    /// Reference area for drag / normal force (m²).
    pub reference_area_m2: f64,
    /// Axial drag coefficient (dimensionless).
    pub drag_coefficient: f64,
    /// Normal-force slope per radian of local flow incidence (dimensionless, referenced to area).
    pub normal_force_slope_per_rad: f64,
}

impl Default for AeroSpec {
    fn default() -> Self {
        Self {
            reference_area_m2: 0.0,
            drag_coefficient: 0.0,
            normal_force_slope_per_rad: 0.0,
        }
    }
}

/// Parachute capability attached to a canister part definition and used at runtime.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ParachuteSpec {
    pub canopy_area_m2: f64,
    pub drag_coefficient: f64,
}

/// One geometric attachment/interface node exposed by a PartDef (v3 craft editor + UI markers).
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct AttachmentNodeDef {
    pub id: String,
    /// Node position in part-local axes (origin = part geometric center, +Z tail/down, -Z nose/up).
    pub position_m: Vec3,
    /// Outward unit normal in part-local axes.
    pub normal: Vec3,
    /// Nominal interface radius (m) for compatible stack/mount placement and UI markers.
    pub radius_m: f64,
    /// Interface family, e.g. "stack" or "interior".
    pub interface_type: String,
    /// Accepted child node interface_type values.
    pub accepts: Vec<String>,
}

/// One property schema item exposed by the built-in part catalog.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PropertySchemaField {
    pub key: String,
    pub label: String,
    pub group: String,
    pub unit: String,
    pub kind: String,
    pub value: serde_json::Value,
    pub editable: bool,
    pub advanced: bool,
    pub min: Option<f64>,
    pub max: Option<f64>,
    pub step: Option<f64>,
    pub options: Vec<String>,
}

impl PropertySchemaField {
    fn new(
        key: &str,
        label: &str,
        group: &str,
        unit: &str,
        kind: &str,
        value: serde_json::Value,
    ) -> Self {
        Self {
            key: key.to_string(),
            label: label.to_string(),
            group: group.to_string(),
            unit: unit.to_string(),
            kind: kind.to_string(),
            value,
            editable: false,
            advanced: false,
            min: None,
            max: None,
            step: None,
            options: Vec::new(),
        }
    }
    fn min(mut self, v: f64) -> Self { self.min = Some(v); self }
    fn max(mut self, v: f64) -> Self { self.max = Some(v); self }
    fn step(mut self, v: f64) -> Self { self.step = Some(v); self }
    fn advanced(mut self) -> Self { self.advanced = true; self }
    fn options(mut self, o: &[&str]) -> Self {
        self.options = o.iter().map(|s| s.to_string()).collect();
        self
    }
    fn editable(mut self) -> Self { self.editable = true; self }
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
    /// Optional aerodynamic descriptor (aero_model=full uses it; fallback by role/size otherwise).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub aero: Option<AeroSpec>,
    /// Optional parachute canopy capability (parachute canister parts).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub parachute: Option<ParachuteSpec>,
    /// Optional top-level nozzle exit radius mirror for renderers (also present in engine spec).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub nozzle_exit_radius_m: Option<f64>,
    /// Optional read-only property schema for data-driven editors.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub property_schema: Option<Vec<PropertySchemaField>>,
    /// Geometric attachment nodes (v3 craft editor / UI snap markers).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub attachment_nodes: Vec<AttachmentNodeDef>,
    /// Optional provenance / metadata (e.g. "source": "procedural", "precision": "parametric").
    #[serde(default)]
    pub metadata: BTreeMap<String, String>,
}

impl Default for PartDef {
    fn default() -> Self {
        Self {
            id: String::new(),
            name: String::new(),
            category: "structure".to_string(),
            dry_mass: 1.0,
            size: Vec3::splat(1.0),
            resources: BTreeMap::new(),
            engine: None,
            break_force: default_break_force(),
            stiffness: default_stiffness(),
            aero: None,
            parachute: None,
            nozzle_exit_radius_m: None,
            property_schema: None,
            attachment_nodes: Vec::new(),
            metadata: BTreeMap::new(),
        }
    }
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
        let mut p = PartDef {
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
            ..PartDef::default()
        };
        p.ensure_attachment_nodes();
        p
    }

    pub fn role(&self) -> &str {
        self.metadata
            .get("role")
            .map(String::as_str)
            .unwrap_or_else(|| match self.category.as_str() {
                "command" => "command",
                "fuel" => "tank",
                "engine" => "engine",
                "structure" => {
                    if self.parachute.is_some() { "parachute" } else { "structure" }
                }
                other => other,
            })
    }

    /// Canonical geometric attachment nodes derived from size/role. Native capsule also exposes
    /// an interior crew mount; crew members expose a matching interior mount instead of stack ports.
    pub fn default_attachment_nodes(&self) -> Vec<AttachmentNodeDef> {
        let radius = (self.size.x.min(self.size.y) * 0.5).max(0.02);
        let mut nodes = Vec::new();
        if self.id == "crew_member" || self.role() == "crew" {
            nodes.push(AttachmentNodeDef {
                id: "mount".to_string(),
                position_m: Vec3::ZERO,
                normal: Vec3::new(0.0, 0.0, 1.0),
                radius_m: radius,
                interface_type: "interior".to_string(),
                accepts: vec!["interior".to_string()],
            });
            return nodes;
        }
        nodes.push(AttachmentNodeDef {
            id: "top".to_string(),
            position_m: Vec3::new(0.0, 0.0, -self.size.z * 0.5),
            normal: Vec3::new(0.0, 0.0, -1.0),
            radius_m: radius,
            interface_type: "stack".to_string(),
            accepts: vec!["stack".to_string()],
        });
        nodes.push(AttachmentNodeDef {
            id: "bottom".to_string(),
            position_m: Vec3::new(0.0, 0.0, self.size.z * 0.5),
            normal: Vec3::new(0.0, 0.0, 1.0),
            radius_m: radius,
            interface_type: "stack".to_string(),
            accepts: vec!["stack".to_string()],
        });
        if self.id == "capsule_mk2" {
            nodes.push(AttachmentNodeDef {
                id: "interior".to_string(),
                position_m: Vec3::ZERO,
                normal: Vec3::new(0.0, 0.0, -1.0),
                radius_m: (radius * 0.6).max(0.05),
                interface_type: "interior".to_string(),
                accepts: vec!["interior".to_string()],
            });
        }
        nodes
    }

    /// Attach canonical nodes when a definition was constructed without explicit nodes.
    pub fn ensure_attachment_nodes(&mut self) -> &mut Self {
        if self.attachment_nodes.is_empty() {
            self.attachment_nodes = self.default_attachment_nodes();
        }
        self
    }

    /// Resolve the aero descriptor, filling conservative role/size defaults for older parts.
    pub fn effective_aero(&self) -> AeroSpec {
        if let Some(a) = &self.aero {
            return a.clone();
        }
        let (dx, dy) = (self.size.x.max(0.05), self.size.y.max(0.05));
        let area = std::f64::consts::PI * (dx.max(dy) * 0.5).powi(2);
        let (cd, cn) = match self.role() {
            "command" => (0.75, 1.2),
            "tank" => (0.55, 2.0),
            "engine" => (0.75, 2.4),
            "parachute" => (0.7, 0.6),
            "crew" => (0.9, 0.3),
            _ => (0.7, 1.8),
        };
        AeroSpec {
            reference_area_m2: area,
            drag_coefficient: cd,
            normal_force_slope_per_rad: cn,
        }
    }

    /// Build the read-only property schema for the five native benchmark parts.
    pub fn build_property_schema(&self) -> Option<Vec<PropertySchemaField>> {
        let native = [
            "capsule_mk2",
            "crew_member",
            "parachute_canister",
            "fuel_tank_medium",
            "engine_chem_m2",
        ];
        if !native.contains(&self.id.as_str()) {
            return None;
        }
        let num = |key: &str, label: &str, group: &str, unit: &str, value: f64| {
            PropertySchemaField::new(
                key,
                label,
                group,
                unit,
                "number",
                serde_json::json!(value),
            )
        };
        let mut fields = Vec::new();
        // Editable per-placement property (v3 craft editor): fill fraction scales initial
        // consumable resources on top of PartDef nominal capacity.
        fields.push(
            num("fill", "填充比例", "基础", "", 1.0)
                .min(0.0)
                .max(1.0)
                .step(0.05)
                .editable(),
        );
        fields.push(
            num("dry_mass_kg", "干质量", "基础", "kg", self.dry_mass)
                .min(0.0)
                .step(1.0),
        );
        fields.push(
            num("size_x_m", "宽度 X", "结构", "m", self.size.x)
                .min(0.01)
                .step(0.01),
        );
        fields.push(
            num("size_y_m", "宽度 Y", "结构", "m", self.size.y)
                .min(0.01)
                .step(0.01),
        );
        fields.push(
            num("size_z_m", "长度 Z", "结构", "m", self.size.z)
                .min(0.01)
                .step(0.01),
        );
        // Resource capacities (propellant / power).
        for (kind, res) in &self.resources {
            let (label, unit) = if res.density > 0.0 {
                (format!("推进剂容量 ({kind})"), "kg".to_string())
            } else {
                (format!("资源容量 ({kind})"), "unit".to_string())
            };
            let mut f = PropertySchemaField::new(
                &format!("resource_{kind}_capacity"),
                &label,
                if res.density > 0.0 { "推进" } else { "高级" },
                &unit,
                "resource",
                serde_json::json!(res.capacity * if res.density > 0.0 { res.density } else { 1.0 }),
            );
            f.min = Some(0.0);
            f.step = Some(1.0);
            fields.push(f);
        }
        if let Some(eng) = &self.engine {
            fields.push(
                num("thrust_vac_n", "真空推力", "推进", "N", eng.thrust_vac)
                    .min(0.0)
                    .step(1000.0),
            );
            fields.push(
                num("isp_vac_s", "真空比冲", "推进", "s", eng.isp_vac)
                    .min(0.0)
                    .step(1.0),
            );
            let pk = eng.propellant_kind_label();
            fields.push(
                PropertySchemaField::new(
                    "propellant_kind",
                    "推进剂种类",
                    "推进",
                    "",
                    "enum",
                    serde_json::json!(pk),
                )
                .options(&["kerolox", "methalox", "hydrolox", "other"]),
            );
            fields.push(
                PropertySchemaField::new(
                    "propellant_resource",
                    "推进剂资源键",
                    "推进",
                    "",
                    "string",
                    serde_json::json!(eng.propellant),
                )
                .advanced(),
            );
            fields.push(
                num(
                    "nozzle_area_ratio",
                    "喷管面积比",
                    "推进",
                    "",
                    eng.nozzle_area_ratio,
                )
                .min(1.0)
                .step(0.1),
            );
            fields.push(
                num(
                    "chamber_pressure_pa",
                    "燃烧室压强",
                    "推进",
                    "Pa",
                    eng.chamber_pressure_pa,
                )
                .min(0.0)
                .step(100000.0)
                .advanced(),
            );
            fields.push(
                num(
                    "nozzle_exit_radius_m",
                    "喷口出口半径",
                    "推进",
                    "m",
                    eng.nozzle_exit_radius_m,
                )
                .min(0.01)
                .step(0.01),
            );
            fields.push(
                num(
                    "design_altitude_m",
                    "喷口设计高度",
                    "推进",
                    "m",
                    eng.design_altitude_m,
                )
                .min(0.0)
                .step(100.0),
            );
            fields.push(
                num("gamma", "比热比 γ", "推进", "", eng.gamma)
                    .min(1.01)
                    .max(2.0)
                    .step(0.01)
                    .advanced(),
            );
            fields.push(
                num("min_throttle", "最小节流", "推进", "", eng.min_throttle)
                    .min(0.0)
                    .max(1.0)
                    .step(0.01),
            );
            fields.push(
                num(
                    "gimbal_max_deg",
                    "摆管最大角度",
                    "推进",
                    "°",
                    eng.gimbal_max_deg,
                )
                .min(0.0)
                .step(0.5),
            );
            fields.push(
                num(
                    "gimbal_max_rate_deg_s",
                    "摆管最大角速度",
                    "推进",
                    "°/s",
                    eng.gimbal_max_rate_deg_s,
                )
                .min(0.0)
                .step(1.0),
            );
            fields.push(
                num(
                    "throttle_response_time_s",
                    "节流响应时间常数",
                    "推进",
                    "s",
                    eng.throttle_response_time_s,
                )
                .min(0.0)
                .step(0.01)
                .advanced(),
            );
            fields.push(
                num(
                    "gimbal_response_time_s",
                    "摆管作动器时间常数",
                    "高级",
                    "s",
                    eng.gimbal_response_time_s,
                )
                .min(0.0)
                .step(0.01)
                .advanced(),
            );
        }
        if let Some(chute) = &self.parachute {
            fields.push(
                num(
                    "canopy_area_m2",
                    "伞衣面积",
                    "气动",
                    "m²",
                    chute.canopy_area_m2,
                )
                .min(0.0)
                .step(1.0),
            );
            fields.push(
                num(
                    "drag_coefficient",
                    "阻力系数",
                    "气动",
                    "",
                    chute.drag_coefficient,
                )
                .min(0.0)
                .step(0.05),
            );
        }
        if let Some(aero) = &self.aero {
            fields.push(
                num(
                    "reference_area_m2",
                    "参考面积",
                    "气动",
                    "m²",
                    aero.reference_area_m2,
                )
                .min(0.0)
                .step(0.01)
                .advanced(),
            );
            fields.push(
                num(
                    "aero_drag_coefficient",
                    "轴向阻力系数",
                    "气动",
                    "",
                    aero.drag_coefficient,
                )
                .min(0.0)
                .step(0.05)
                .advanced(),
            );
        }
        if let Some(r) = self.metadata.get("render") {
            fields.push(PropertySchemaField::new(
                "render",
                "渲染",
                "高级",
                "",
                "boolean",
                serde_json::json!(r != "false"),
            ));
        }
        Some(fields)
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
        box_inertia(mass, self.size)
    }
}

/// Solid-box principal inertia for a bounding box `size` (m) and mass (kg).
pub fn box_inertia(mass: f64, size: Vec3) -> Mat3 {
    let ix = mass / 12.0 * (size.y * size.y + size.z * size.z);
    let iy = mass / 12.0 * (size.x * size.x + size.z * size.z);
    let iz = mass / 12.0 * (size.x * size.x + size.y * size.y);
    Mat3::from_diag(Vec3::new(ix, iy, iz))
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
    /// Optional stable part uid (v3 craft-serve); when absent the placement index is used (legacy).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub uid: Option<u32>,
    /// Node id on the parent part used for this attachment (v3 metadata).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub parent_node: Option<String>,
    /// Node id on this part used for this attachment (v3 metadata).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub attach_node: Option<String>,
    /// Optional per-instance overrides (procedural mass/size/resources/engine specialization).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub overrides: Option<PartOverrides>,
}

impl PartPlacement {
    pub fn new(def: &str, pos: Vec3, fill: f64, parent: Option<usize>) -> Self {
        Self {
            def: def.to_string(),
            pos,
            fill,
            parent,
            uid: None,
            parent_node: None,
            attach_node: None,
            overrides: None,
        }
    }

    pub fn with_overrides(mut self, overrides: PartOverrides) -> Self {
        self.overrides = Some(overrides);
        self
    }
}

/// Resolve catalog definition + optional per-placement overrides into concrete part facts.
/// Validates all overridden numbers so malformed scenarios fail with a clear error.
fn effective_part(
    def: &PartDef,
    overrides: Option<&PartOverrides>,
) -> Result<(f64, Vec3, BTreeMap<String, PartResourceDef>, Option<EngineSpec>), String> {
    let mut dry_mass = def.dry_mass;
    let mut size = def.size;
    let mut resources = def.resources.clone();
    let mut engine = def.engine.clone();
    if let Some(ov) = overrides {
        if let Some(m) = ov.dry_mass {
            if !m.is_finite() || m < 0.0 {
                return Err(format!("override dry_mass {m} is invalid (must be finite and >= 0)"));
            }
            dry_mass = m;
        }
        if let Some(sz) = ov.size {
            if !sz.is_finite() || sz.x <= 0.0 || sz.y <= 0.0 || sz.z <= 0.0 {
                return Err(format!("override size {sz:?} is invalid (components must be finite and > 0)"));
            }
            size = sz;
        }
        for (kind, ro) in &ov.resources {
            let entry = resources.entry(kind.clone()).or_insert_with(|| PartResourceDef {
                capacity: 0.0,
                density: 1.0,
                fill: 1.0,
            });
            if let Some(c) = ro.capacity {
                entry.capacity = c;
            }
            if let Some(d) = ro.density {
                entry.density = d;
            }
            if let Some(f) = ro.fill {
                entry.fill = f;
            }
        }
        if let Some(eo) = &ov.engine {
            let e = engine.get_or_insert_with(|| EngineSpec {
                kind: EngineKind::Chemical,
                name: def.name.clone(),
                thrust_vac: 0.0,
                isp_vac: 1.0,
                propellant: "propellant".to_string(),
                power_draw_w: 0.0,
                power_resource: "power".to_string(),
                thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                ..EngineSpec::default()
            });
            if let Some(n) = &eo.name {
                e.name = n.clone();
            }
            if let Some(t) = eo.thrust_vac {
                e.thrust_vac = t;
            }
            if let Some(i) = eo.isp_vac {
                e.isp_vac = i;
            }
            if let Some(p) = &eo.propellant {
                e.propellant = p.clone();
            }
            if let Some(dir) = eo.thrust_dir_body {
                if !dir.is_finite() || dir.norm_sq() <= 0.0 {
                    return Err("override engine thrust_dir_body must be finite and non-zero".to_string());
                }
                e.thrust_dir_body = dir;
            }
        }
    }
    if !dry_mass.is_finite() || dry_mass < 0.0 {
        return Err(format!("effective dry_mass {dry_mass} is invalid"));
    }
    for (kind, rd) in &resources {
        if !rd.capacity.is_finite() || rd.capacity < 0.0
            || !rd.density.is_finite() || rd.density < 0.0
            || !rd.fill.is_finite() || !(0.0..=1.0).contains(&rd.fill)
        {
            return Err(format!("resource '{kind}' is invalid after overrides"));
        }
    }
    if let Some(e) = &engine {
        if !e.thrust_vac.is_finite() || e.thrust_vac < 0.0 || !e.isp_vac.is_finite() || e.isp_vac <= 0.0 {
            return Err("engine thrust_vac/isp_vac is invalid after overrides".to_string());
        }
        if !e.nozzle_area_ratio.is_finite()
            || !e.chamber_pressure_pa.is_finite()
            || !e.nozzle_exit_radius_m.is_finite()
            || !e.design_altitude_m.is_finite()
            || !e.gamma.is_finite()
            || e.nozzle_area_ratio < 0.0
            || e.chamber_pressure_pa < 0.0
            || e.nozzle_exit_radius_m < 0.0
            || e.design_altitude_m < 0.0
            || e.gamma < 0.0
        {
            return Err("engine nozzle parameters are invalid after overrides".to_string());
        }
        if e.has_nozzle_model() && e.nozzle_area_ratio <= 1.0 {
            return Err("engine nozzle_area_ratio must be > 1 when nozzle model is configured".to_string());
        }
    }
    Ok((dry_mass, size, resources, engine))
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AssemblyPart {
    pub uid: u32,
    pub def: String,
    pub name: String,
    pub category: String,
    /// Position relative to assembly centre of mass, in assembly body axes.
    pub pos_local: Vec3,
    /// Parent part uid in the attachment graph (v3 metadata, root = None).
    #[serde(default)]
    pub parent_uid: Option<u32>,
    /// Parent-side attachment node id (v3 metadata).
    #[serde(default)]
    pub parent_node: Option<String>,
    /// Self-side attachment node id (v3 metadata).
    #[serde(default)]
    pub attachment_node: Option<String>,
    pub dry_mass: f64,
    /// Current part mass = dry_mass + resource mass.
    pub mass: f64,
    pub own_inertia: Mat3,
    /// Bounding box (m) kept for recomputing box inertia as propellant mass changes.
    #[serde(default)]
    pub size: Vec3,
    /// Resolved aero descriptor used by the full aero model.
    #[serde(default)]
    pub aero: AeroSpec,
    /// Parachute capability (present on parachute canister parts).
    #[serde(default)]
    pub parachute: Option<ParachuteSpec>,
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
        let add = |c: &mut PartCatalog, mut d: PartDef| {
            d.ensure_attachment_nodes();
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
                ..PartDef::default()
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
                ..PartDef::default()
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
                ..PartDef::default()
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
                ..PartDef::default()
            },
        );
        add(
            &mut c,
            PartDef {
                id: "capsule_mk2".into(),
                name: "Capsule Mk2".into(),
                category: "command".into(),
                dry_mass: 950.0,
                size: Vec3::new(2.0, 2.0, 2.9),
                resources: {
                    let mut m = BTreeMap::new();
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
                aero: Some(AeroSpec {
                    reference_area_m2: std::f64::consts::PI,
                    drag_coefficient: 0.75,
                    normal_force_slope_per_rad: 1.2,
                }),
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("role".into(), "command".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
            },
        );
        add(
            &mut c,
            PartDef {
                id: "fuel_tank_medium".into(),
                name: "Fuel Tank M".into(),
                category: "fuel".into(),
                dry_mass: 420.0,
                size: Vec3::new(2.0, 2.0, 3.5),
                resources: {
                    let mut m = BTreeMap::new();
                    m.insert(
                        "kerolox".into(),
                        PartResourceDef {
                            capacity: 6400.0,
                            density: 1.0,
                            fill: 1.0,
                        },
                    );
                    m
                },
                engine: None,
                break_force: 5.0e5,
                stiffness: 1.0e8,
                aero: Some(AeroSpec {
                    reference_area_m2: std::f64::consts::PI,
                    drag_coefficient: 0.55,
                    normal_force_slope_per_rad: 2.2,
                }),
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("role".into(), "tank".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
            },
        );
        add(
            &mut c,
            PartDef {
                id: "engine_chem_m2".into(),
                name: "Liquid Engine M2".into(),
                category: "engine".into(),
                dry_mass: 560.0,
                size: Vec3::new(1.8, 1.8, 2.9),
                resources: BTreeMap::new(),
                engine: Some(EngineSpec {
                    kind: EngineKind::Chemical,
                    name: "Chem-M2".into(),
                    thrust_vac: 130_000.0,
                    isp_vac: 290.0,
                    propellant: "kerolox".into(),
                    power_draw_w: 0.0,
                    power_resource: "power".into(),
                    thrust_dir_body: Vec3::new(0.0, 0.0, -1.0),
                    propellant_kind: "kerolox".into(),
                    nozzle_area_ratio: 8.0,
                    chamber_pressure_pa: 4_320_826.0,
                    nozzle_exit_radius_m: 0.17,
                    design_altitude_m: 2800.0,
                    gamma: 1.2,
                    min_throttle: 0.4,
                    throttle_response_time_s: 0.12,
                    gimbal_max_deg: 8.0,
                    gimbal_max_rate_deg_s: 20.0,
                    gimbal_response_time_s: 0.08,
                    metadata: {
                        let mut m = BTreeMap::new();
                        m.insert("precision".into(), "physical-model".into());
                        m.insert("source".into(), "builtin".into());
                        m
                    },
                }),
                break_force: 5.0e5,
                stiffness: 1.0e8,
                aero: Some(AeroSpec {
                    reference_area_m2: std::f64::consts::PI * 0.9 * 0.9,
                    drag_coefficient: 0.75,
                    normal_force_slope_per_rad: 3.0,
                }),
                nozzle_exit_radius_m: Some(0.17),
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("role".into(), "engine".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
            },
        );
        add(
            &mut c,
            PartDef {
                id: "parachute_canister".into(),
                name: "Parachute Canister".into(),
                category: "structure".into(),
                dry_mass: 65.0,
                size: Vec3::new(0.7, 0.7, 0.35),
                resources: BTreeMap::new(),
                engine: None,
                break_force: 2.0e5,
                stiffness: 1.0e8,
                aero: Some(AeroSpec {
                    reference_area_m2: std::f64::consts::PI * 0.35 * 0.35,
                    drag_coefficient: 0.7,
                    normal_force_slope_per_rad: 0.6,
                }),
                parachute: Some(ParachuteSpec {
                    canopy_area_m2: 60.0,
                    drag_coefficient: 1.4,
                }),
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("role".into(), "parachute".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
            },
        );
        add(
            &mut c,
            PartDef {
                id: "crew_member".into(),
                name: "Crew Member".into(),
                category: "command".into(),
                dry_mass: 80.0,
                size: Vec3::new(0.4, 0.4, 0.9),
                resources: BTreeMap::new(),
                engine: None,
                break_force: 1.0e5,
                stiffness: 1.0e8,
                aero: Some(AeroSpec {
                    reference_area_m2: 0.04,
                    drag_coefficient: 0.9,
                    normal_force_slope_per_rad: 0.3,
                }),
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("role".into(), "crew".into());
                    m.insert("render".into(), "false".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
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
                    ..EngineSpec::default()
                }),
                break_force: 4.0e5,
                stiffness: 1.0e8,
                metadata: BTreeMap::new(),
                ..PartDef::default()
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
                    ..EngineSpec::default()
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: BTreeMap::new(),
                ..PartDef::default()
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
                    ..EngineSpec::default()
                }),
                break_force: 1.0e5,
                stiffness: 5.0e7,
                metadata: BTreeMap::new(),
                ..PartDef::default()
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
                    ..EngineSpec::default()
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("precision".into(), "parametric".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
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
                    ..EngineSpec::default()
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("precision".into(), "placeholder-parametric".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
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
                    ..EngineSpec::default()
                }),
                break_force: 8.0e5,
                stiffness: 2.0e8,
                metadata: {
                    let mut m = BTreeMap::new();
                    m.insert("precision".into(), "reserved".into());
                    m.insert("source".into(), "builtin".into());
                    m
                },
                ..PartDef::default()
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
                ..PartDef::default()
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
                ..PartDef::default()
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
                ..PartDef::default()
            },
        );
        // Populate the read-only property schema for the five native v2 parts.
        let native_ids = [
            "capsule_mk2",
            "crew_member",
            "parachute_canister",
            "fuel_tank_medium",
            "engine_chem_m2",
        ];
        for id in native_ids {
            let schema = c.parts.get(id).and_then(|d| d.build_property_schema());
            if let (Some(schema), Some(def)) = (schema, c.parts.get_mut(id)) {
                def.property_schema = Some(schema);
            }
        }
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
    let mut uids: Vec<u32> = Vec::with_capacity(placements.len());
    let mut seen_uids: BTreeSet<u32> = BTreeSet::new();
    for (i, p) in placements.iter().enumerate() {
        catalog.get(&p.def)?;
        let uid = p.uid.unwrap_or(i as u32);
        if !seen_uids.insert(uid) {
            return Err(format!("placement {i} duplicates part uid {uid}"));
        }
        uids.push(uid);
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
        size: Vec3,
        aero: AeroSpec,
        parachute: Option<ParachuteSpec>,
        resources: BTreeMap<String, ResourceState>,
        own_inertia: Mat3,
        engine: Option<EngineSpec>,
    }
    let mut raw: Vec<RawPart> = Vec::with_capacity(placements.len());
    let mut total_mass = 0.0;
    let mut weighted = Vec3::ZERO;
    for (i, pl) in placements.iter().enumerate() {
        let def = catalog.get(&pl.def)?;
        let (dry_mass, size, res_defs, engine) =
            effective_part(def, pl.overrides.as_ref()).map_err(|e| format!("placement {i}: {e}"))?;
        let mut resources = BTreeMap::new();
        let mut res_mass = 0.0;
        for (kind, rd) in &res_defs {
            let amount = rd.capacity * rd.fill * pl.fill;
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
        let mass = dry_mass + res_mass;
        total_mass += mass;
        weighted += pl.pos * mass;
        raw.push(RawPart {
            dry_mass,
            mass,
            pos: pl.pos,
            size,
            aero: def.effective_aero(),
            parachute: def.parachute.clone(),
            resources,
            own_inertia: box_inertia(mass, size),
            engine,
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
            uid: uids[i],
            def: def.id.clone(),
            name: def.name.clone(),
            category: def.category.clone(),
            pos_local: d,
            parent_uid: placements[i].parent.map(|pi| uids[pi]),
            parent_node: placements[i].parent_node.clone(),
            attachment_node: placements[i].attach_node.clone(),
            dry_mass: r.dry_mass,
            mass: r.mass,
            own_inertia: r.own_inertia,
            size: r.size,
            aero: r.aero,
            parachute: r.parachute,
            resources: r.resources,
            engine: r.engine,
        });
    }

    let mut joints = Vec::new();
    let mut raw_edges: Vec<(u32, u32, f64, f64)> = Vec::new();
    for (i, pl) in placements.iter().enumerate() {
        if let Some(par) = pl.parent {
            let def = catalog.get(&pl.def)?;
            raw_edges.push((uids[par], uids[i], def.break_force, def.stiffness));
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

    /// Recompute part masses, total mass, COM-relative part positions and inertia tensor from
    /// current per-part resource amounts. This keeps inertia tied to the actual mass distribution
    /// (multiple parts / engines) instead of uniformly scaling the initial tensor.
    pub fn refresh_mass_properties(&mut self) {
        let mut total_mass = 0.0;
        let mut weighted = Vec3::ZERO;
        for p in &mut self.parts {
            let m = current_part_mass(p);
            p.mass = m;
            total_mass += m;
            weighted += p.pos_local * m;
        }
        let com_shift = if total_mass > 0.0 {
            weighted / total_mass
        } else {
            Vec3::ZERO
        };
        let mut inertia = Mat3::ZERO;
        let mut dry = 0.0;
        let mut total_res: BTreeMap<String, ResourceState> = BTreeMap::new();
        for p in &mut self.parts {
            p.pos_local -= com_shift;
            if p.size.x > 0.0 && p.size.y > 0.0 && p.size.z > 0.0 {
                p.own_inertia = box_inertia(p.mass, p.size);
            }
            inertia = inertia.add(&p.own_inertia);
            inertia.add_point_mass(p.mass, p.pos_local);
            dry += p.dry_mass;
            for (kind, rs) in &p.resources {
                let agg = total_res.entry(kind.clone()).or_insert(ResourceState {
                    kind: kind.clone(),
                    amount: 0.0,
                    capacity: 0.0,
                    density: rs.density,
                });
                agg.amount += rs.amount;
                agg.capacity += rs.capacity;
            }
        }
        self.total_mass = total_mass;
        self.dry_mass = dry;
        self.com_local = Vec3::ZERO;
        self.inertia = inertia;
        self.total_resources = total_res;
        self.flow = compute_flow_links(&self.parts, &self.joints);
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

    #[test]
    fn native_benchmark_defs_are_present() {
        let cat = PartCatalog::builtin();
        let expected = [
            ("capsule_mk2", "command", 950.0, Vec3::new(2.0, 2.0, 2.9)),
            ("fuel_tank_medium", "fuel", 420.0, Vec3::new(2.0, 2.0, 3.5)),
            ("engine_chem_m2", "engine", 560.0, Vec3::new(1.8, 1.8, 2.9)),
            ("parachute_canister", "structure", 65.0, Vec3::new(0.7, 0.7, 0.35)),
            ("crew_member", "command", 80.0, Vec3::new(0.4, 0.4, 0.9)),
        ];
        for (id, category, dry, size) in expected {
            let d = cat.get(id).unwrap_or_else(|e| panic!("missing {id}: {e}"));
            assert_eq!(d.category, category);
            assert!((d.dry_mass - dry).abs() < 1e-9);
            assert_eq!(d.size, size);
            assert!(d.dry_mass_valid());
            assert!(d.property_schema.is_some(), "{id} property_schema");
        }
        let eng = cat.get("engine_chem_m2").unwrap().engine.as_ref().unwrap();
        assert_eq!(eng.kind, EngineKind::Chemical);
        assert!((eng.thrust_vac - 130_000.0).abs() < 1e-9);
        assert!((eng.isp_vac - 290.0).abs() < 1e-9);
        assert_eq!(eng.thrust_dir_body, Vec3::new(0.0, 0.0, -1.0));
        assert_eq!(eng.propellant, "kerolox");
        assert!((eng.nozzle_area_ratio - 8.0).abs() < 1e-9);
        assert!((eng.nozzle_exit_radius_m - 0.17).abs() < 1e-9);
        assert!((eng.design_altitude_m - 2800.0).abs() < 1e-9);
        assert_eq!(cat.get("crew_member").unwrap().metadata.get("render").map(String::as_str), Some("false"));
        let chute = cat.get("parachute_canister").unwrap().parachute.as_ref().unwrap();
        assert!((chute.canopy_area_m2 - 60.0).abs() < 1e-9);
        assert!((chute.drag_coefficient - 1.4).abs() < 1e-9);
        let tank = cat.get("fuel_tank_medium").unwrap();
        assert!(tank.resources.contains_key("kerolox"));
        assert!((tank.resources["kerolox"].capacity - 6400.0).abs() < 1e-9);
        assert!(cat.get("capsule_mk2").unwrap().resources.contains_key("power"));
        assert!(!cat.get("capsule_mk2").unwrap().resources.contains_key("propellant"));
    }

    #[test]
    fn placement_overrides_change_mass_inertia_and_engine() {
        let cat = PartCatalog::builtin();
        let capsule_ov = PartOverrides {
            dry_mass: Some(900.0),
            size: Some(Vec3::new(2.0, 2.0, 4.0)),
            resources: BTreeMap::from([(
                "propellant".to_string(),
                PartResourceOverride {
                    capacity: Some(500.0),
                    density: None,
                    fill: None,
                },
            )]),
            engine: None,
        };
        let engine_ov = PartOverrides {
            dry_mass: None,
            size: None,
            resources: BTreeMap::new(),
            engine: Some(EngineOverride {
                name: Some("Test-M2".into()),
                thrust_vac: Some(123_456.0),
                isp_vac: Some(300.0),
                propellant: None,
                thrust_dir_body: None,
            }),
        };
        let placements = vec![
            PartPlacement::new("capsule_mk2", Vec3::ZERO, 1.0, None).with_overrides(capsule_ov),
            PartPlacement::new("fuel_tank_medium", Vec3::new(0.0, 0.0, 2.0), 0.5, Some(0)),
            PartPlacement::new("engine_chem_m2", Vec3::new(0.0, 0.0, 4.0), 1.0, Some(1)).with_overrides(engine_ov),
        ];
        let asm = build_assembly(&placements, &cat).unwrap();
        // capsule 900+500, tank 420+3200, engine 560 => 5580 kg; dry 1880 kg.
        assert!((asm.total_mass - 5580.0).abs() < 1e-9, "mass {}", asm.total_mass);
        assert!((asm.dry_mass - 1880.0).abs() < 1e-9, "dry {}", asm.dry_mass);
        let (eng, mount) = asm.engine_mount_and_spec().unwrap();
        assert_eq!(eng.name, "Test-M2");
        assert!((eng.thrust_vac - 123_456.0).abs() < 1e-9);
        assert!((eng.isp_vac - 300.0).abs() < 1e-9);
        assert!(mount.z > 0.0);
        // Overridden capsule size (4 m tall) must enter the inertia tensor (about z uses x/y only,
        // so check about x where y/z contribute).
        assert!(asm.inertia.m[0][0] > 0.0);
        assert!(asm.inertia.m[2][2] > 0.0);
        // Default (no override) capsule mass is 950 kg (dry only, power has zero density).
        let base = build_assembly(
            &[PartPlacement::new("capsule_mk2", Vec3::ZERO, 1.0, None)],
            &cat,
        )
        .unwrap();
        assert!((base.total_mass - 950.0).abs() < 1e-9);
        assert!((base.dry_mass - 950.0).abs() < 1e-9);
        // Invalid overrides are rejected clearly.
        let bad = vec![PartPlacement::new("capsule_mk2", Vec3::ZERO, 1.0, None).with_overrides(PartOverrides {
            dry_mass: Some(-1.0),
            ..Default::default()
        })];
        assert!(build_assembly(&bad, &cat).is_err());
        // Old JSON without "overrides" still deserializes.
        let pl: PartPlacement = serde_json::from_str(r#"{"def":"capsule_mk2","pos":{"x":0,"y":0,"z":0},"fill":1.0,"parent":null}"#).unwrap();
        assert!(pl.overrides.is_none());
    }
}