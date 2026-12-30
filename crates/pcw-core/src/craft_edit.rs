//! v3 headless craft editing service (`pcw-headless craft-serve`).
//!
//! A small JSON-Lines state machine that edits a native `pcw.craft/1` package through part
//! attachment nodes, keeps stable part uids/connections, maintains an undo/redo stack and
//! re-runs the exact same `Scenario` -> `Simulation::craft_analysis` path used by the runtime
//! `serve` protocol after every successful mutation.

use crate::builder::{AttachmentNodeDef, PartCatalog, PartDef};
use crate::v4;
use crate::math::Quat;
use crate::scenario::Scenario;
use crate::simulation::Simulation;
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};

const UNDO_LIMIT: usize = 100;
const EARTH_RADIUS_M: f64 = 6_371_000.0;

#[derive(Debug, Clone)]
struct ApiError {
    code: &'static str,
    message: String,
}

fn err(code: &'static str, message: impl Into<String>) -> ApiError {
    ApiError {
        code,
        message: message.into(),
    }
}

pub struct CraftEditor {
    craft: Option<Value>,
    base_package: Option<Value>,
    active_path: Option<PathBuf>,
    revision: u64,
    undo: Vec<Value>,
    redo: Vec<Value>,
    analysis: Value,
    validation: Value,
    pending_warnings: Vec<String>,
    closing: bool,
}

impl Default for CraftEditor {
    fn default() -> Self {
        Self::new()
    }
}

impl CraftEditor {
    pub fn new() -> Self {
        Self {
            craft: None,
            base_package: None,
            active_path: None,
            revision: 0,
            undo: Vec::new(),
            redo: Vec::new(),
            analysis: Value::Null,
            validation: json!({"errors": [], "warnings": []}),
            pending_warnings: Vec::new(),
            closing: false,
        }
    }

    pub fn is_closing(&self) -> bool {
        self.closing
    }

    /// Handle one JSON request value.
    pub fn handle_request(&mut self, req: Value) -> Value {
        let id = req.get("id").cloned().unwrap_or(Value::Null);
        let op = match req.get("op").and_then(|v| v.as_str()) {
            Some(s) => s.to_string(),
            None => {
                return self.error_response(id, err("invalid_request", "missing string field 'op'"));
            }
        };
        if op == "catalog" {
            let catalog = PartCatalog::builtin().catalog_json();
            return json!({"id": id, "ok": true, "catalog": catalog});
        }
        let result = match op.as_str() {
            "open" => self.op_open(&req),
            "new" => self.op_new(&req),
            "get_state" => self.op_get_state(),
            "add_part" => self.op_add_part(&req),
            "move_part" => self.op_move_part(&req),
            "detach_part" => self.op_detach_part(&req),
            "remove_part" => self.op_remove_part(&req),
            "set_property" => self.op_set_property(&req),
            "set_geometry" => self.op_set_geometry(&req),
            "set_stage_plan" => self.op_set_stage_plan(&req),
            "undo" => self.op_undo(),
            "redo" => self.op_redo(),
            "save" => self.op_save(&req, false),
            "save_as" => self.op_save(&req, true),
            "close" | "quit" => {
                self.closing = true;
                Ok(json!({"closing": true, "craft": self.craft}))
            }
            other => Err(err("unknown_op", format!("unknown op '{other}'"))),
        };
        match result {
            Ok(mut extra) => self.success_response(id, &mut extra),
            Err(e) => self.error_response(id, e),
        }
    }

    fn state_parts(&self) -> Value {
        let mut m = Map::new();
        m.insert("craft".to_string(), self.craft.clone().unwrap_or(Value::Null));
        m.insert("analysis".to_string(), self.analysis.clone());
        m.insert("validation".to_string(), self.validation.clone());
        Value::Object(m)
    }

    fn success_response(&self, id: Value, extra: &mut Value) -> Value {
        let mut m = Map::new();
        m.insert("id".to_string(), id);
        m.insert("ok".to_string(), Value::Bool(true));
        m.insert("revision".to_string(), json!(self.revision));
        m.insert(
            "craft".to_string(),
            self.craft.clone().unwrap_or(Value::Null),
        );
        m.insert("analysis".to_string(), self.analysis.clone());
        m.insert("validation".to_string(), self.validation.clone());
        m.insert("can_undo".to_string(), Value::Bool(!self.undo.is_empty()));
        m.insert("can_redo".to_string(), Value::Bool(!self.redo.is_empty()));
        if let Some(obj) = extra.as_object() {
            for (k, v) in obj {
                m.insert(k.clone(), v.clone());
            }
        }
        Value::Object(m)
    }

    fn error_response(&self, id: Value, e: ApiError) -> Value {
        json!({
            "id": id,
            "ok": false,
            "revision": self.revision,
            "error": {"code": e.code, "message": e.message},
        })
    }

    fn require_craft(&self) -> Result<&Value, ApiError> {
        self.craft.as_ref().ok_or_else(|| err("no_craft", "no craft is open; use 'open' first"))
    }

    // ---- opening & normalization ----------------------------------------------------------

    fn op_new(&mut self, req: &Value) -> Result<Value, ApiError> {
        let controller = req
            .get("controller")
            .and_then(|v| v.as_str())
            .unwrap_or("ctrl_uncrewed");
        let catalog = PartCatalog::builtin();
        let def = catalog
            .get(controller)
            .map_err(|e| err("invalid_def", e))?
            .clone();
        if def.kind != "controller" && def.role() != "controller" && def.category != "command" {
            return Err(err("invalid_def", format!("'{controller}' is not a controller part")));
        }
        let part = default_part_value(&catalog, &def, 0)?;
        let craft = normalize_craft(json!({
            "format": "pcw.craft/1",
            "label": "MVP 载具",
            "coordinate_system": "craft_local",
            "parts": [part],
            "connections": [],
            "stage_plan": [],
            "stages": [],
        }))
        .map_err(|e| err(e.code, e.message))?;
        let mut craft = craft;
        let base_pkg = wrap_craft_in_default_package(craft.clone());
        let (pkg, analysis, validation) = sync_and_analyze(&mut craft, &base_pkg, &[])
            .map_err(|e| err("validation_error", e))?;
        self.craft = Some(craft);
        self.base_package = Some(pkg);
        self.active_path = None;
        self.revision = 1;
        self.undo.clear();
        self.redo.clear();
        self.analysis = analysis;
        self.validation = validation;
        self.pending_warnings.clear();
        Ok(self.state_parts())
    }

    fn op_set_geometry(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let catalog = PartCatalog::builtin();
        let uid = req_u64(req, "uid")?;
        let mut candidate = craft;
        let mut parts = candidate
            .get("parts")
            .and_then(|v| v.as_array())
            .cloned()
            .ok_or_else(|| err("invalid_craft", "craft.parts missing"))?;
        let idx = parts
            .iter()
            .position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
            .ok_or_else(|| err("not_found", format!("part uid {uid} not found")))?;
        let def_id = parts[idx].get("def").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let def = catalog.get(&def_id).map_err(|e| err("invalid_def", e))?.clone();
        if !def.mvp_visible || def.shape.is_none() || def.kind == "engine" || def.role() == "engine" {
            return Err(err("not_parametric", format!("part uid {uid} ('{def_id}') has no editable frustum geometry")));
        }
        let shape = def.shape.clone().unwrap();
        let cur = part_geometry(&parts[idx], &def);
        let mut rb = cur.0;
        let mut rt = cur.1;
        let mut h = cur.2;
        for (key, dst) in [("r_bottom_m", &mut rb), ("r_top_m", &mut rt), ("height_m", &mut h)] {
            if let Some(v) = req.get(key) {
                if v.is_null() { continue; }
                let n = v.as_f64().ok_or_else(|| err("invalid_geometry", format!("'{key}' must be a number")))?;
                if !n.is_finite() { return Err(err("invalid_geometry", format!("'{key}' must be finite"))); }
                *dst = n;
            }
        }
        // v5: radius edits are always permitted (subject only to shape range); occupancy only locks
        // length/end-plane movement.
        if rb < shape.r_min_m || rb > shape.r_max_m || rt < shape.r_min_m || rt > shape.r_max_m {
            return Err(err("invalid_geometry", format!("radius out of range {}..{}", shape.r_min_m, shape.r_max_m)));
        }
        if h < shape.height_min_m || h > shape.height_max_m {
            return Err(err("invalid_geometry", format!("height out of range {}..{}", shape.height_min_m, shape.height_max_m)));
        }
        let extend_end: Option<bool> = match req.get("extend_end") {
            None | Some(Value::Null) => None,
            Some(v) => match v.as_str() {
                Some("top") => Some(false), // top is the moving end -> bottom fixed
                Some("bottom") => Some(true), // bottom is the moving end -> top fixed
                _ => return Err(err("invalid_request", "'extend_end' must be 'top' or 'bottom'")),
            },
        };
        let auto_resize: bool = match req.get("auto_resize") {
            None | Some(Value::Null) => false,
            Some(v) => v.as_bool().ok_or_else(|| err("invalid_request", "'auto_resize' must be a boolean"))?,
        };
        let eps = 1e-9_f64;
        let rb_changed = (rb - cur.0).abs() > eps;
        let rt_changed = (rt - cur.1).abs() > eps;
        let h_changed = (h - cur.2).abs() > eps;
        let top_info = node_occupant_info(&parts, uid, "top");
        let bottom_info = node_occupant_info(&parts, uid, "bottom");
        let top_occ = top_info.is_occupied();
        let bottom_occ = bottom_info.is_occupied();
        // Validate height/occupancy constraints BEFORE mutating anything (atomic commit).
        let mut new_center_y: Option<f64> = None;
        if h_changed {
            if top_occ && bottom_occ {
                return Err(err(
                    "node_occupied",
                    format!(
                        "cannot change height_m: both top and bottom nodes of uid {uid} are occupied ({}; {}). Detach at least one connection first (e.g. remove/detach child uid {} or detach parent uid {}).",
                        top_info.describe(uid, "top"),
                        bottom_info.describe(uid, "bottom"),
                        top_info.first_child_uid().map(|u| u.to_string()).unwrap_or_else(|| "none".into()),
                        top_info.parent_uid().map(|u| u.to_string()).unwrap_or_else(|| "none".into())
                    ),
                ));
            }
            let fixed_top = match extend_end {
                Some(false) => {
                    if top_occ {
                        return Err(err(
                            "node_occupied",
                            format!(
                                "cannot stretch top end of uid {uid}: {}. Use extend_end='bottom' to keep the occupied top plane fixed, or {}.",
                                top_info.describe(uid, "top"),
                                top_info.detach_hint(uid)
                            ),
                        ));
                    }
                    false
                }
                Some(true) => {
                    if bottom_occ {
                        return Err(err(
                            "node_occupied",
                            format!(
                                "cannot stretch bottom end of uid {uid}: {}. Use extend_end='top' to keep the occupied bottom plane fixed, or {}.",
                                bottom_info.describe(uid, "bottom"),
                                bottom_info.detach_hint(uid)
                            ),
                        ));
                    }
                    true
                }
                None => {
                    if top_occ {
                        true
                    } else if bottom_occ {
                        false
                    } else {
                        // Both ends free: backward-compatible default keeps the bottom plane fixed.
                        false
                    }
                }
            };
            let old_center = part_position_local(&parts[idx]);
            let fixed_plane_y = old_center.y + if fixed_top { cur.2 * 0.5 } else { -cur.2 * 0.5 };
            let nc_y = fixed_plane_y - if fixed_top { h * 0.5 } else { -h * 0.5 };
            new_center_y = Some(nc_y);
        }
        // v5 auto_resize: sync only the directly adjacent part on each changed radius endpoint
        // (one hop, never recursive). Validate every affected neighbor before any mutation.
        let mut neighbor_updates: Vec<(usize, &'static str, f64, u64, String)> = Vec::new();
        if auto_resize {
            let mut endpoint_checks: Vec<(&str, f64, bool, &NodeOccupantInfo)> = Vec::new();
            if rt_changed { endpoint_checks.push(("top", rt, top_occ, &top_info)); }
            if rb_changed { endpoint_checks.push(("bottom", rb, bottom_occ, &bottom_info)); }
            for (self_side, target_r, occupied, info) in endpoint_checks {
                if !occupied { continue; }
                let neighbor = if let Some((pu, pn)) = &info.parent {
                    Some((*pu, pn.clone()))
                } else {
                    info.children.first().map(|(cu, cn)| (*cu, cn.clone()))
                };
                let Some((neighbor_uid, neighbor_side)) = neighbor else { continue };
                if neighbor_side != "top" && neighbor_side != "bottom" { continue; }
                let Some(ni) = parts.iter().position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(neighbor_uid)) else { continue };
                let ndef_id = parts[ni].get("def").and_then(|v| v.as_str()).unwrap_or("");
                let ndef = catalog.get(ndef_id).map_err(|e| err("invalid_def", e))?.clone();
                let Some(nshape) = ndef.shape.as_ref() else {
                    continue;
                };
                if target_r < nshape.r_min_m || target_r > nshape.r_max_m {
                    return Err(err(
                        "auto_resize_out_of_range",
                        format!(
                            "auto_resize target radius {:.4} m for uid {uid} {self_side} is out of range {:.4}..{:.4} m for adjacent uid {neighbor_uid} {neighbor_side} ('{ndef_id}'); no geometry was changed",
                            target_r, nshape.r_min_m, nshape.r_max_m
                        ),
                    ));
                }
                let field = if neighbor_side == "top" { "r_top_m" } else { "r_bottom_m" };
                if let Some(existing) = neighbor_updates.iter_mut().find(|(i, f, _, _, _)| *i == ni && *f == field) {
                    existing.2 = target_r;
                } else {
                    neighbor_updates.push((ni, field, target_r, neighbor_uid, neighbor_side));
                }
            }
        }
        // Apply validated neighbor radius sync first (same atomic transaction).
        let mut auto_resized_uids: Vec<u64> = Vec::new();
        for (ni, field, target_r, neighbor_uid, _side) in &neighbor_updates {
            let ndef_id = parts[*ni].get("def").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let ndef = catalog.get(&ndef_id).map_err(|e| err("invalid_def", e))?.clone();
            let ncur = part_geometry(&parts[*ni], &ndef);
            let (nrb, nrt) = if *field == "r_top_m" {
                (ncur.0, *target_r)
            } else {
                (*target_r, ncur.1)
            };
            apply_part_geometry(&mut parts[*ni], &ndef, nrb, nrt, ncur.2);
            if !auto_resized_uids.contains(neighbor_uid) {
                auto_resized_uids.push(*neighbor_uid);
            }
        }
        apply_part_geometry(&mut parts[idx], &def, rb, rt, h);
        if let Some(nc_y) = new_center_y {
            let mut new_center = part_position_local(&parts[idx]);
            new_center.y = nc_y;
            parts[idx]["position_local_m"] = json!(new_center.to_array());
            parts[idx]["pos"] = json!(v4::v4_to_legacy(new_center).to_array());
        }
        recompute_positions(&mut parts, &catalog)?;
        candidate["parts"] = Value::Array(parts);
        let mut resp = self.commit(candidate, "validation_error")?;
        auto_resized_uids.sort_unstable();
        if let Some(obj) = resp.as_object_mut() {
            obj.insert("auto_resized_uids".into(), json!(auto_resized_uids));
        }
        Ok(resp)
    }

    fn op_open(&mut self, req: &Value) -> Result<Value, ApiError> {
        let (package, path) = if let Some(p) = req.get("path").and_then(|v| v.as_str()) {
            let pbuf = PathBuf::from(p);
            let text = std::fs::read_to_string(&pbuf)
                .map_err(|e| err("io_error", format!("read '{}': {e}", pbuf.display())))?;
            let v: Value = serde_json::from_str(&text)
                .map_err(|e| err("invalid_json", format!("parse '{}': {e}", pbuf.display())))?;
            (v, Some(pbuf))
        } else if let Some(c) = req.get("craft") {
            (c.clone(), None)
        } else {
            return Err(err("invalid_request", "open requires 'path' or 'craft'"));
        };
        self.open_package(package, path)?;
        Ok(self.state_parts())
    }

    fn open_package(&mut self, package: Value, path: Option<PathBuf>) -> Result<(), ApiError> {
        let (raw_craft, mut base_pkg) = if package.get("format").and_then(|v| v.as_str())
            == Some("pcw.craft/1")
            && package.get("craft").is_some()
        {
            (
                package.get("craft").cloned().unwrap_or(Value::Null),
                package.clone(),
            )
        } else if package.get("parts").is_some() {
            let c = package.clone();
            (c, wrap_craft_in_default_package(package.clone()))
        } else {
            return Err(err(
                "invalid_craft",
                "input must be a pcw.craft/1 package or craft object with parts",
            ));
        };
        let mut craft = normalize_craft(raw_craft)?;
        let mut warnings = Vec::new();
        let (pkg, analysis, validation) = sync_and_analyze(&mut craft, &base_pkg, &warnings)
            .map_err(|e| err("invalid_craft", e))?;
        warnings = Vec::new();
        let _ = warnings;
        base_pkg = pkg;
        self.craft = Some(craft);
        self.base_package = Some(base_pkg);
        self.active_path = path;
        self.revision = 0;
        self.undo.clear();
        self.redo.clear();
        self.analysis = analysis;
        self.validation = validation;
        self.pending_warnings.clear();
        Ok(())
    }

    fn op_get_state(&self) -> Result<Value, ApiError> {
        self.require_craft()?;
        Ok(self.state_parts())
    }

    // ---- mutations ------------------------------------------------------------------------

    fn commit(&mut self, candidate: Value, error_code: &'static str) -> Result<Value, ApiError> {
        let base = self
            .base_package
            .as_ref()
            .ok_or_else(|| err("no_craft", "no craft is open"))?
            .clone();
        let pending = std::mem::take(&mut self.pending_warnings);
        let mut candidate = match normalize_craft(candidate) {
            Ok(c) => c,
            Err(e) => {
                self.pending_warnings = pending;
                return Err(err(error_code, e.message));
            }
        };
        match sync_and_analyze(&mut candidate, &base, &pending) {
            Ok((pkg, analysis, validation)) => {
                self.pending_warnings.clear();
                if let Some(old) = self.craft.replace(candidate) {
                    self.undo.push(old);
                    if self.undo.len() > UNDO_LIMIT {
                        self.undo.remove(0);
                    }
                }
                self.redo.clear();
                self.base_package = Some(pkg);
                self.analysis = analysis;
                self.validation = validation;
                self.revision = self.revision.saturating_add(1);
                Ok(self.state_parts())
            }
            Err(e) => {
                self.pending_warnings = pending;
                Err(err(error_code, e))
            }
        }
    }

    fn op_add_part(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let catalog = PartCatalog::builtin();
        let def_id = req
            .get("def")
            .and_then(|v| v.as_str())
            .ok_or_else(|| err("invalid_request", "add_part requires string 'def'"))?;
        let def = catalog
            .get(def_id)
            .map_err(|e| err("invalid_def", e))?
            .clone();
        let mut candidate = craft.clone();
        let mut parts = candidate
            .get("parts")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        let mut new_uid = parts
            .iter()
            .filter_map(|p| p.get("uid").and_then(|u| u.as_u64()))
            .max()
            .map(|m| m + 1)
            .unwrap_or(0);
        while parts
            .iter()
            .any(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(new_uid))
        {
            new_uid += 1;
        }
        let mut new_part = default_part_value(&catalog, &def, new_uid)?;
        // Explicit v4 frustum geometry (controller/tank only; engine geometry is not parametric).
        let geom_req = req.get("geometry").filter(|v| !v.is_null());
        let mut explicit_geom = false;
        let mut rb_in: Option<f64> = None;
        let mut rt_in: Option<f64> = None;
        let mut h_in: Option<f64> = None;
        if let Some(g) = geom_req {
            if !g.is_object() {
                return Err(err("invalid_geometry", "geometry must be an object"));
            }
            if def.kind == "engine" || def.role() == "engine" || !def.mvp_visible || def.shape.is_none() {
                return Err(err("not_parametric", format!("def '{}' has no editable frustum geometry", def.id)));
            }
            let sh = def.shape.clone().unwrap();
            for (k, dst) in [("r_bottom_m", &mut rb_in), ("r_top_m", &mut rt_in), ("height_m", &mut h_in)] {
                if let Some(v) = g.get(k) {
                    if v.is_null() { continue; }
                    let n = v.as_f64().ok_or_else(|| err("invalid_geometry", format!("geometry.{k} must be a number")))?;
                    if !n.is_finite() { return Err(err("invalid_geometry", format!("geometry.{k} must be finite"))); }
                    if k == "height_m" {
                        if n < sh.height_min_m || n > sh.height_max_m {
                            return Err(err("invalid_geometry", format!("height out of range {}..{}", sh.height_min_m, sh.height_max_m)));
                        }
                    } else if n < sh.r_min_m || n > sh.r_max_m {
                        return Err(err("invalid_geometry", format!("radius out of range {}..{}", sh.r_min_m, sh.r_max_m)));
                    }
                    *dst = Some(n);
                    explicit_geom = true;
                }
            }
        }
        // property_overrides validation happens before touching the candidate tree.
        if let Some(overrides) = req.get("property_overrides") {
            let obj = overrides
                .as_object()
                .ok_or_else(|| err("invalid_request", "property_overrides must be an object"))?;
            for (key, value) in obj {
                validate_property(&def, key, value)?;
                new_part[key] = value.clone();
            }
        }
        // Apply geometry / derived engine height.
        if def.kind == "engine" || def.role() == "engine" {
            let l = new_part.get("nozzle_length_m").and_then(|v| v.as_f64())
                .unwrap_or_else(|| def.nozzle_length_m.max(0.78));
            if !(0.30..=2.00).contains(&l) {
                return Err(err("invalid_geometry", "nozzle_length_m out of range 0.30..2.00"));
            }
            let h = def.base_height_m.max(0.05) + l;
            new_part["height_m"] = json!(h);
            new_part["size"] = json!([def.size.x, def.size.y, h]);
        } else if explicit_geom {
            let cur = part_geometry(&new_part, &def);
            apply_part_geometry(&mut new_part, &def, rb_in.unwrap_or(cur.0), rt_in.unwrap_or(cur.1), h_in.unwrap_or(cur.2));
        }
        let attach = req.get("attach_to").filter(|v| !v.is_null());
        if let Some(attach) = attach {
            let uid = req_u64(attach, "uid")?;
            let node_id = req_str(attach, "node")?;
            let pi = parts.iter().position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
                .ok_or_else(|| err("not_found", format!("parent part uid {uid} not found")))?;
            let parent = parts[pi].clone();
            let parent_def_id = parent.get("def").and_then(|v| v.as_str()).unwrap_or("");
            let parent_def = catalog
                .get(parent_def_id)
                .map_err(|e| err("invalid_def", e))?;
            let parent_nodes = v4_nodes_for_part(&parent, parent_def);
            let pnode = parent_nodes
                .iter()
                .find(|n| n.id == node_id)
                .ok_or_else(|| err("node_not_found", format!("node '{node_id}' not found on uid {uid}")))?
                .clone();
            if node_occupied(&parts, uid, &node_id, None) {
                return Err(err("node_occupied", format!("node '{node_id}' on uid {uid} is already occupied")));
            }
            let child_nodes = v4_nodes_for_part(&new_part, &def);
            let cnode = choose_child_node(&pnode, &child_nodes, None)
                .ok_or_else(|| err("incompatible_interface", format!("def '{}' has no node compatible with uid {uid} node '{node_id}'", def.id)))?
                .clone();
            // Omitted controller/tank geometry inherits the parent interface radius on the mated face.
            if def.mvp_visible && (def.kind == "tank" || def.kind == "controller") {
                let sh = def.shape.clone().unwrap();
                let mut g = part_geometry(&new_part, &def);
                let mate_radius = pnode.radius_m.clamp(sh.r_min_m, sh.r_max_m);
                if let Some(cn) = child_nodes.iter().find(|n| n.id == cnode.id) {
                    if cn.id == "top" && !explicit_geom {
                        g.1 = mate_radius;
                    } else if cn.id == "bottom" && !explicit_geom {
                        g.0 = mate_radius;
                    }
                }
                apply_part_geometry(&mut new_part, &def, g.0, g.1, g.2);
            }
            let child_nodes2 = v4_nodes_for_part(&new_part, &def);
            let cnode2 = child_nodes2.iter().find(|n| n.id == cnode.id).unwrap_or(&cnode);
            let parent_pos = part_position_local(&parent);
            let child_pos = parent_pos + pnode.position_m - cnode2.position_m;
            if !child_pos.is_finite() {
                return Err(err("invalid_value", "computed part position is not finite"));
            }
            new_part["parent"] = json!(uid);
            new_part["parent_node"] = json!(node_id);
            new_part["attach_node"] = json!(cnode.id);
            new_part["position_local_m"] = json!(child_pos.to_array());
            sync_legacy_pos(&mut new_part);
        } else {
            let as_root = req.get("as_root").and_then(|v| v.as_bool()).unwrap_or(false);
            let replace_root = req
                .get("replace_root")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            if !parts.is_empty() && as_root && replace_root {
                parts.clear();
                candidate["stage_plan"] = json!([]);
                candidate["stages"] = json!([]);
                new_uid = 0;
                new_part["uid"] = json!(new_uid);
                candidate["primary_uid"] = json!(0);
                new_part["parent"] = Value::Null;
                new_part["parent_node"] = Value::Null;
                new_part["attach_node"] = Value::Null;
                new_part["position_local_m"] = json!([0.0, 0.0, 0.0]);
                new_part["pos"] = json!([0.0, 0.0, 0.0]);
            } else if !parts.is_empty() {
                let legacy = is_legacy_non_mvp_craft(&parts);
                if legacy {
                    if as_root {
                        return Err(err(
                            "root_exists",
                            "craft already has parts; as_root requires replace_root=true to replace the existing craft",
                        ));
                    }
                    return Err(err("root_exists", "craft already has a root part"));
                }
                if as_root {
                    return Err(err(
                        "root_exists",
                        "craft already has parts; as_root requires replace_root=true to replace the existing craft",
                    ));
                }
                // v5: free (unattached) part placed at an explicit craft-local position.
                let Some(pos) = parse_position_local_m(req)? else {
                    return Err(err(
                        "invalid_request",
                        "free part (add_part without attach_to) requires 'position_local_m': [x, y, z]",
                    ));
                };
                new_part["parent"] = Value::Null;
                new_part["parent_node"] = Value::Null;
                new_part["attach_node"] = Value::Null;
                new_part["position_local_m"] = json!(pos.to_array());
                sync_legacy_pos(&mut new_part);
            } else {
                // Empty craft: first part becomes the root at origin (legacy behavior).
                if let Some(pos) = parse_position_local_m(req)? {
                    new_part["position_local_m"] = json!(pos.to_array());
                    sync_legacy_pos(&mut new_part);
                } else {
                    new_part["position_local_m"] = json!([0.0, 0.0, 0.0]);
                    new_part["pos"] = json!([0.0, 0.0, 0.0]);
                }
                new_part["parent"] = Value::Null;
                new_part["parent_node"] = Value::Null;
                new_part["attach_node"] = Value::Null;
                candidate["primary_uid"] = json!(new_uid);
            }
        }
        parts.push(new_part);
        let _ = recompute_positions(&mut parts, &catalog);
        candidate["parts"] = Value::Array(parts);
        self.commit(candidate, "validation_error")
    }

    fn op_move_part(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let catalog = PartCatalog::builtin();
        let uid = req_u64(req, "uid")?;
        let mut candidate = craft.clone();
        let mut parts = candidate
            .get("parts")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        let idx = parts
            .iter()
            .position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
            .ok_or_else(|| err("not_found", format!("part uid {uid} not found")))?;
        let primary_uid = primary_uid_of_craft(&candidate).unwrap_or(0);
        if uid == primary_uid {
            return Err(err("cannot_move_root", "primary controller cannot be moved or detached as a free part"));
        }
        let attach = req.get("attach_to").filter(|v| !v.is_null());
        if let Some(attach) = attach {
            let target_uid = req_u64(attach, "uid")?;
            let target_node = req_str(attach, "node")?;
            if target_uid == uid || is_descendant(&parts, target_uid, uid) {
                return Err(err("cycle", "cannot attach a part to itself or its own subtree"));
            }
            let pi = parts
                .iter()
                .position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(target_uid))
                .ok_or_else(|| err("not_found", format!("target parent uid {target_uid} not found")))?;
            let target = parts[pi].clone();
            let target_def_id = target.get("def").and_then(|v| v.as_str()).unwrap_or("");
            let target_def = catalog
                .get(target_def_id)
                .map_err(|e| err("invalid_def", e))?;
            let target_nodes = v4_nodes_for_part(&target, target_def);
            let pnode = target_nodes
                .iter()
                .find(|n| n.id == target_node)
                .ok_or_else(|| err("node_not_found", format!("node '{target_node}' not found on uid {target_uid}")))?
                .clone();
            if node_occupied(&parts, target_uid, &target_node, Some(uid)) {
                return Err(err(
                    "node_occupied",
                    format!("node '{target_node}' on uid {target_uid} is already occupied"),
                ));
            }
            let child_def_id = parts[idx].get("def").and_then(|v| v.as_str()).unwrap_or("");
            let child_def = catalog
                .get(child_def_id)
                .map_err(|e| err("invalid_def", e))?;
            let child_nodes = v4_nodes_for_part(&parts[idx], child_def);
            let existing_self = parts[idx]
                .get("attach_node")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string());
            let cnode = choose_child_node(&pnode, &child_nodes, existing_self.as_deref())
                .ok_or_else(|| err("incompatible_interface", format!("def '{child_def_id}' has no node compatible with uid {target_uid} node '{target_node}'")))?;
            parts[idx]["parent"] = json!(target_uid);
            parts[idx]["parent_node"] = json!(target_node);
            parts[idx]["attach_node"] = json!(cnode.id);
            recompute_positions(&mut parts, &catalog)?;
            candidate["parts"] = Value::Array(parts);
            return self.commit(candidate, "validation_error");
        }
        // v5: free move / detach from parent. Requires explicit craft-local position.
        let Some(pos) = parse_position_local_m(req)? else {
            return Err(err(
                "invalid_request",
                "move_part requires 'attach_to' or free-move 'position_local_m': [x, y, z]",
            ));
        };
        // Detach from parent (if any): selected part becomes the root of its subtree; all
        // descendants keep their relative geometry because attached positions are recomputed
        // from the parent node graph.
        parts[idx]["parent"] = Value::Null;
        parts[idx]["parent_node"] = Value::Null;
        parts[idx]["attach_node"] = Value::Null;
        parts[idx]["position_local_m"] = json!(pos.to_array());
        sync_legacy_pos(&mut parts[idx]);
        recompute_positions(&mut parts, &catalog)?;
        candidate["parts"] = Value::Array(parts);
        self.commit(candidate, "validation_error")
    }

    fn op_detach_part(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let catalog = PartCatalog::builtin();
        let uid = req_u64(req, "uid")?;
        let mut candidate = craft;
        let mut parts = candidate
            .get("parts")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        let idx = parts
            .iter()
            .position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
            .ok_or_else(|| err("not_found", format!("part uid {uid} not found")))?;
        let has_parent = parts[idx].get("parent").and_then(|v| v.as_u64()).is_some();
        if !has_parent {
            return Ok(json!({
                "detached": false,
                "message": format!("part uid {uid} has no parent connection; nothing changed"),
            }));
        }
        parts[idx]["parent"] = Value::Null;
        parts[idx]["parent_node"] = Value::Null;
        parts[idx]["attach_node"] = Value::Null;
        // Keep current position_local_m / pos unchanged; recompute only maintains descendants.
        recompute_positions(&mut parts, &catalog)?;
        candidate["parts"] = Value::Array(parts);
        let mut resp = self.commit(candidate, "validation_error")?;
        if let Some(obj) = resp.as_object_mut() {
            obj.insert("detached".into(), json!(true));
            obj.insert("message".into(), json!(format!("part uid {uid} detached; position_local_m preserved")));
        }
        Ok(resp)
    }

    fn op_remove_part(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let uid = req_u64(req, "uid")?;
        let cascade = req.get("cascade").and_then(|v| v.as_bool()).unwrap_or(false);
        let mut candidate = craft;
        let mut parts = candidate
            .get("parts")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        parts
            .iter()
            .position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
            .ok_or_else(|| err("not_found", format!("part uid {uid} not found")))?;
        let primary_uid = primary_uid_of_craft(&candidate).unwrap_or(0);
        if uid == primary_uid {
            return Err(err(
                "cannot_remove_root",
                "primary controller part cannot be removed (even with cascade=true)",
            ));
        }
        let legacy = is_legacy_non_mvp_craft(&parts);
        let direct_children: Vec<u64> = parts
            .iter()
            .filter(|p| p.get("parent").and_then(|v| v.as_u64()) == Some(uid))
            .filter_map(|p| p.get("uid").and_then(|v| v.as_u64()))
            .collect();
        if !cascade && legacy && !direct_children.is_empty() {
            return Err(err(
                "has_children",
                format!("part uid {uid} has child parts; pass cascade=true to remove the subtree"),
            ));
        }
        let mut remove_set = vec![uid];
        if cascade {
            let mut cursor = 0usize;
            while cursor < remove_set.len() {
                let cur = remove_set[cursor];
                for p in &parts {
                    if p.get("parent").and_then(|v| v.as_u64()) == Some(cur) {
                        if let Some(cu) = p.get("uid").and_then(|v| v.as_u64()) {
                            if !remove_set.contains(&cu) {
                                remove_set.push(cu);
                            }
                        }
                    }
                }
                cursor += 1;
            }
        } else {
            // Default v5 semantics: only remove selected part; its direct children become
            // free assembly roots at their existing position_local_m (subtrees stay connected).
            for child_uid in &direct_children {
                if let Some(cp) = parts
                    .iter_mut()
                    .find(|p| p.get("uid").and_then(|v| v.as_u64()) == Some(*child_uid))
                {
                    cp["parent"] = Value::Null;
                    cp["parent_node"] = Value::Null;
                    cp["attach_node"] = Value::Null;
                }
            }
        }
        parts.retain(|p| {
            p.get("uid")
                .and_then(|v| v.as_u64())
                .map(|u| !remove_set.contains(&u))
                .unwrap_or(true)
        });
        candidate["parts"] = Value::Array(parts);
        // Prune only removed uids from stage_plan / stages; retained subtree references stay.
        if let Some(stages) = candidate.get_mut("stages").and_then(|v| v.as_array_mut()) {
            for st in stages.iter_mut() {
                if let Some(arr) = st.get_mut("parts").and_then(|v| v.as_array_mut()) {
                    arr.retain(|v| {
                        v.as_u64()
                            .map(|u| !remove_set.contains(&u))
                            .unwrap_or(false)
                    });
                }
            }
            stages.retain(|st| {
                st.get("parts")
                    .and_then(|v| v.as_array())
                    .map(|a| !a.is_empty())
                    .unwrap_or(false)
            });
            for (i, st) in stages.iter_mut().enumerate() {
                st["index"] = json!(i);
            }
        }
        let pruned = prune_stage_plan(&mut candidate, &remove_set);
        if pruned {
            self.pending_warnings
                .push("stage_plan_pruned: removed part references were dropped from stage_plan".to_string());
        }
        // Recompute positions for surviving parts so promoted children keep stable geometry.
        if let Some(arr) = candidate.get("parts").and_then(|v| v.as_array()).cloned() {
            if !arr.is_empty() {
                let mut parts_fixed = arr;
                let _ = recompute_positions(&mut parts_fixed, &PartCatalog::builtin());
                candidate["parts"] = Value::Array(parts_fixed);
            }
        }
        self.commit(candidate, "validation_error")
    }

    fn op_set_property(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let catalog = PartCatalog::builtin();
        let uid = req_u64(req, "uid")?;
        let key = req_str(req, "key")?;
        let value = req
            .get("value")
            .ok_or_else(|| err("invalid_request", "set_property requires 'value'"))?;
        let mut candidate = craft;
        let parts = candidate
            .get_mut("parts")
            .and_then(|v| v.as_array_mut())
            .ok_or_else(|| err("invalid_craft", "craft.parts missing"))?;
        let part = parts
            .iter_mut()
            .find(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
            .ok_or_else(|| err("not_found", format!("part uid {uid} not found")))?;
        let def_id = part.get("def").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let def = catalog.get(&def_id).map_err(|e| err("invalid_def", e))?.clone();
        validate_property(&def, &key, value)?;
        part[&key] = value.clone();
        if key == "nozzle_length_m" {
            if let Some(l) = value.as_f64() {
                part["height_m"] = json!(def.base_height_m.max(0.05) + l);
                part["size"] = json!([def.size.x, def.size.y, def.base_height_m.max(0.05) + l]);
            }
        }
        let mut parts_owned = candidate
            .get("parts")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        recompute_positions(&mut parts_owned, &catalog)?;
        candidate["parts"] = Value::Array(parts_owned);
        self.commit(candidate, "validation_error")
    }

    fn op_set_stage_plan(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let plan = req
            .get("stage_plan")
            .cloned()
            .ok_or_else(|| err("invalid_request", "set_stage_plan requires 'stage_plan'"))?;
        if !plan.is_array() {
            return Err(err("stage_plan_invalid", "stage_plan must be an array"));
        }
        if let Some(arr) = plan.as_array() {
            let known: std::collections::BTreeSet<u64> = craft
                .get("parts")
                .and_then(|v| v.as_array())
                .map(|ps| {
                    ps.iter()
                        .filter_map(|p| p.get("uid").and_then(|u| u.as_u64()))
                        .collect()
                })
                .unwrap_or_default();
            for st in arr {
                if let Some(actions) = st.get("actions").and_then(|a| a.as_array()) {
                    for act in actions {
                        if let Some(ps) = act.get("parts").and_then(|p| p.as_array()) {
                            for p in ps {
                                if let Some(u) = p.as_u64() {
                                    if !known.contains(&u) {
                                        return Err(err(
                                            "stage_plan_invalid",
                                            format!("stage plan references unknown part uid {u}"),
                                        ));
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        let mut candidate = craft;
        candidate["stage_plan"] = plan;
        self.commit(candidate, "stage_plan_invalid")
    }

    fn restore_snapshot(&mut self, mut snapshot: Value) -> Result<Value, ApiError> {
        let base = self
            .base_package
            .as_ref()
            .ok_or_else(|| err("no_craft", "no craft is open"))?
            .clone();
        let pending = Vec::new();
        let (pkg, analysis, validation) = sync_and_analyze(&mut snapshot, &base, &pending)
            .map_err(|e| err("validation_error", e))?;
        self.craft = Some(snapshot);
        self.base_package = Some(pkg);
        self.analysis = analysis;
        self.validation = validation;
        self.revision = self.revision.saturating_add(1);
        Ok(self.state_parts())
    }

    fn op_undo(&mut self) -> Result<Value, ApiError> {
        self.require_craft()?;
        let prev = self.undo.pop().ok_or_else(|| err("nothing_to_undo", "undo stack is empty"))?;
        if let Some(cur) = self.craft.clone() {
            self.redo.push(cur);
            if self.redo.len() > UNDO_LIMIT {
                self.redo.remove(0);
            }
        }
        self.restore_snapshot(prev)
    }

    fn op_redo(&mut self) -> Result<Value, ApiError> {
        self.require_craft()?;
        let next = self.redo.pop().ok_or_else(|| err("nothing_to_redo", "redo stack is empty"))?;
        if let Some(cur) = self.craft.clone() {
            self.undo.push(cur);
            if self.undo.len() > UNDO_LIMIT {
                self.undo.remove(0);
            }
        }
        self.restore_snapshot(next)
    }

    fn op_save(&mut self, req: &Value, save_as: bool) -> Result<Value, ApiError> {
        self.require_craft()?;
        let path_arg = req.get("path").and_then(|v| v.as_str()).map(|s| s.to_string());
        let path = match path_arg {
            Some(p) if !p.trim().is_empty() => PathBuf::from(p),
            _ => {
                if save_as {
                    return Err(err("no_path", "save_as requires a non-empty 'path'"));
                }
                self.active_path
                    .clone()
                    .ok_or_else(|| err("no_path", "no previous save path; use save_as with a path"))?
            }
        };
        if let Some(parent) = path.parent() {
            if !parent.as_os_str().is_empty() {
                std::fs::create_dir_all(parent)
                    .map_err(|e| err("io_error", format!("create '{}': {e}", parent.display())))?;
            }
        }
        let pkg = self
            .base_package
            .as_ref()
            .ok_or_else(|| err("no_craft", "no craft is open"))?;
        let mut out_pkg = pkg.clone();
        out_pkg["craft"] = self.craft.clone().unwrap_or(Value::Null);
        let text = serde_json::to_string_pretty(&out_pkg)
            .map_err(|e| err("io_error", format!("serialize package: {e}")))?;
        let tmp = PathBuf::from(format!("{}.tmp", path.display()));
        std::fs::write(&tmp, text.as_bytes())
            .map_err(|e| err("io_error", format!("write '{}': {e}", tmp.display())))?;
        if path.exists() {
            let _ = std::fs::remove_file(&path);
        }
        std::fs::rename(&tmp, &path)
            .map_err(|e| err("io_error", format!("rename '{}' -> '{}': {e}", tmp.display(), path.display())))?;
        self.active_path = Some(path.clone());
        let mut extra = self.state_parts();
        if let Some(obj) = extra.as_object_mut() {
            obj.insert("path".to_string(), json!(path.display().to_string()));
        }
        Ok(extra)
    }

    /// Used by the headless CLI to pre-open `--craft <path>` without emitting a response.
    pub fn preopen(&mut self, path: &str) -> Result<(), String> {
        let p = PathBuf::from(path);
        let text = std::fs::read_to_string(&p).map_err(|e| format!("read '{}': {e}", p.display()))?;
        let v: Value =
            serde_json::from_str(&text).map_err(|e| format!("parse '{}': {e}", p.display()))?;
        self.open_package(v, Some(p))
            .map_err(|e| format!("{}: {}", e.code, e.message))
    }
}

// ---- helpers ------------------------------------------------------------------------------

fn req_u64(v: &Value, key: &str) -> Result<u64, ApiError> {
    v.get(key)
        .and_then(|x| x.as_u64())
        .ok_or_else(|| err("invalid_request", format!("missing integer field '{key}'")))
}

fn req_str(v: &Value, key: &str) -> Result<String, ApiError> {
    v.get(key)
        .and_then(|x| x.as_str())
        .map(|s| s.to_string())
        .ok_or_else(|| err("invalid_request", format!("missing string field '{key}'")))
}

fn find_part<'a>(parts: &'a [Value], uid: u64) -> Option<&'a Value> {
    parts
        .iter()
        .find(|p| p.get("uid").and_then(|v| v.as_u64()) == Some(uid))
}

fn part_geometry(part: &Value, def: &PartDef) -> (f64, f64, f64) {
    if let Some(sh) = &def.shape {
        let rb = part.get("r_bottom_m").and_then(|v| v.as_f64()).unwrap_or(sh.r_bottom_m);
        let rt = part.get("r_top_m").and_then(|v| v.as_f64()).unwrap_or(sh.r_top_m);
        let h = part.get("height_m").and_then(|v| v.as_f64()).unwrap_or(sh.height_m);
        (rb, rt, h)
    } else {
        let r = def.size.x.min(def.size.y) * 0.5;
        (r, r, def.size.z)
    }
}

fn apply_part_geometry(part: &mut Value, def: &PartDef, rb: f64, rt: f64, h: f64) {
    part["r_bottom_m"] = json!(rb);
    part["r_top_m"] = json!(rt);
    part["height_m"] = json!(h);
    part["size"] = json!([2.0 * rb.max(rt), 2.0 * rb.max(rt), h]);
    if def.kind != "engine" && def.role() != "engine" {
        part["pos"] = part.get("pos").cloned().unwrap_or_else(|| json!([0.0, 0.0, 0.0]));
    }
}

fn default_color_for_kind(kind: &str) -> &'static str {
    match kind {
        "tank" => "#c7d0da",
        "engine" => "#b06a3a",
        "controller" => "#8a9099",
        _ => "#9aa4b0",
    }
}

fn default_part_value(catalog: &PartCatalog, def: &PartDef, uid: u64) -> Result<Value, ApiError> {
    let _ = catalog;
    let (rb, rt, h) = if let Some(sh) = &def.shape {
        if def.kind == "engine" || def.role() == "engine" {
            let l = def.nozzle_length_m.max(0.78);
            (sh.r_bottom_m, sh.r_top_m, def.base_height_m.max(0.05) + l)
        } else {
            (sh.r_bottom_m, sh.r_top_m, sh.height_m)
        }
    } else {
        let r = def.size.x.min(def.size.y) * 0.5;
        (r, r, def.size.z)
    };
    let mut p = json!({
        "uid": uid,
        "def": def.id,
        "name": def.name,
        "category": def.category,
        "kind": def.kind,
        "mvp_visible": def.mvp_visible,
        "role": def.role(),
        "stage": Value::Null,
        "position_local_m": [0.0, 0.0, 0.0],
        "pos": [0.0, 0.0, 0.0],
        "rot": [1.0, 0.0, 0.0, 0.0],
        "r_bottom_m": rb,
        "r_top_m": rt,
        "height_m": h,
        "size": [2.0 * rb.max(rt), 2.0 * rb.max(rt), h],
        "color": default_color_for_kind(&def.kind),
        "fill": 1.0,
        "render": def.role() != "crew",
        "crew": if def.role() == "crew" { 1 } else { 0 },
        "parent": Value::Null,
        "parent_node": Value::Null,
        "attach_node": Value::Null,
        "source_ref": {"created_by": "craft-serve"},
    });
    if let Some(eng) = &def.engine {
        p["max_gimbal_deg"] = json!(eng.gimbal_max_deg);
        p["nozzle_length_m"] = json!(eng.nozzle_length_m.max(def.nozzle_length_m).max(0.78));
        p["gimbal_rate_deg_s"] = json!(eng.gimbal_max_rate_deg_s);
        p["min_throttle"] = json!(eng.min_throttle);
    }
    if def.id == "ctrl_uncrewed" {
        p["color"] = json!("#8a9099");
    }
    Ok(p)
}

fn v4_nodes_for_part(part: &Value, def: &PartDef) -> Vec<AttachmentNodeDef> {
    let (rb, rt, h) = part_geometry(part, def);
    let kind_engine = def.kind == "engine" || def.role() == "engine";
    let mut nodes = Vec::new();
    let is_crew = def.role() == "crew" || def.id == "crew_member";
    if is_crew {
        nodes.push(AttachmentNodeDef {
            id: "mount".into(), position_m: crate::math::Vec3::ZERO, kind: "interior".into(),
            normal: crate::math::Vec3::new(0.0, -1.0, 0.0), radius_m: rb.max(0.02),
            interface_type: "interior".into(), accepts: vec!["interior".into()],
        });
        return nodes;
    }
    nodes.push(AttachmentNodeDef {
        id: "top".into(), kind: "axial".into(),
        position_m: crate::math::Vec3::new(0.0, h * 0.5, 0.0),
        normal: crate::math::Vec3::new(0.0, 1.0, 0.0),
        radius_m: (if kind_engine { rt } else { rt }).max(0.02),
        interface_type: "stack".into(), accepts: vec!["stack".into()],
    });
    nodes.push(AttachmentNodeDef {
        id: "bottom".into(), kind: "axial".into(),
        position_m: crate::math::Vec3::new(0.0, -h * 0.5, 0.0),
        normal: crate::math::Vec3::new(0.0, -1.0, 0.0),
        radius_m: rb.max(0.02),
        interface_type: "stack".into(), accepts: vec!["stack".into()],
    });
    if def.id == "capsule_mk2" {
        nodes.push(AttachmentNodeDef {
            id: "interior".into(), kind: "interior".into(),
            position_m: crate::math::Vec3::ZERO,
            normal: crate::math::Vec3::new(0.0, 1.0, 0.0),
            radius_m: (rb * 0.6).max(0.05),
            interface_type: "interior".into(), accepts: vec!["interior".into()],
        });
    }
    nodes
}

fn part_position_local(part: &Value) -> crate::math::Vec3 {
    if let Some(arr) = part.get("position_local_m").and_then(|v| v.as_array()) {
        if arr.len() == 3 {
            return crate::math::Vec3::new(
                arr[0].as_f64().unwrap_or(0.0),
                arr[1].as_f64().unwrap_or(0.0),
                arr[2].as_f64().unwrap_or(0.0),
            );
        }
    }
    let legacy = part_vec3(part, "pos").unwrap_or(crate::math::Vec3::ZERO);
    v4::legacy_to_v4(legacy)
}

fn sync_legacy_pos(part: &mut Value) {
    let v = part_position_local(part);
    let l = v4::v4_to_legacy(v);
    part["pos"] = json!(l.to_array());
    part["position_local_m"] = json!(v.to_array());
}

/// Recompute every non-root part's position_local_m from its parent attachment node pair.
fn recompute_positions(parts: &mut [Value], catalog: &PartCatalog) -> Result<(), ApiError> {
    // Iterate to topological order (parents first).
    let mut done: std::collections::BTreeSet<u64> = std::collections::BTreeSet::new();
    for _ in 0..(parts.len() + 2) {
        let mut progress = false;
        for i in 0..parts.len() {
            let uid = parts[i].get("uid").and_then(|v| v.as_u64()).unwrap_or(0);
            if done.contains(&uid) { continue; }
            let parent = parts[i].get("parent").and_then(|v| v.as_u64());
            let Some(pu) = parent else {
                // Preserve an explicitly positioned root. It starts at the origin for new crafts,
                // but geometry edits that keep an occupied bottom plane fixed may translate the root
                // along +Y (craft-local), and that anchor must survive later reflows.
                let has_pos = parts[i]
                    .get("position_local_m")
                    .and_then(|v| v.as_array())
                    .map(|a| a.len() == 3)
                    .unwrap_or(false);
                if has_pos {
                    sync_legacy_pos(&mut parts[i]);
                } else {
                    parts[i]["position_local_m"] = json!([0.0, 0.0, 0.0]);
                    parts[i]["pos"] = json!([0.0, 0.0, 0.0]);
                }
                done.insert(uid);
                progress = true;
                continue;
            };
            if !done.contains(&pu) { continue; }
            let Some(pi) = parts.iter().position(|p| p.get("uid").and_then(|v| v.as_u64()) == Some(pu)) else {
                return Err(err("invalid_craft", format!("parent uid {pu} not found")));
            };
            let pdef = catalog.get(parts[pi].get("def").and_then(|v| v.as_str()).unwrap_or("")).map_err(|e| err("invalid_def", e))?;
            let cdef = catalog.get(parts[i].get("def").and_then(|v| v.as_str()).unwrap_or("")).map_err(|e| err("invalid_def", e))?;
            let pnodes = v4_nodes_for_part(&parts[pi], pdef);
            let cnodes = v4_nodes_for_part(&parts[i], cdef);
            let pn_id = parts[i].get("parent_node").and_then(|v| v.as_str()).unwrap_or("bottom");
            let cn_id = parts[i].get("attach_node").and_then(|v| v.as_str()).unwrap_or("top");
            let pn = pnodes.iter().find(|n| n.id == pn_id)
                .or_else(|| pnodes.iter().find(|n| n.id == "bottom"))
                .ok_or_else(|| err("node_not_found", format!("node '{pn_id}' not found on uid {pu}")))?;
            let cn = cnodes.iter().find(|n| n.id == cn_id)
                .or_else(|| cnodes.iter().find(|n| n.id == "top"))
                .ok_or_else(|| err("node_not_found", format!("node '{cn_id}' not found on uid {uid}")))?;
            let ppos = part_position_local(&parts[pi]);
            let cpos = ppos + pn.position_m - cn.position_m;
            parts[i]["position_local_m"] = json!(cpos.to_array());
            sync_legacy_pos(&mut parts[i]);
            done.insert(uid);
            progress = true;
        }
        if !progress { break; }
    }
    Ok(())
}

#[derive(Default)]
struct NodeOccupantInfo {
    parent: Option<(u64, String)>,
    children: Vec<(u64, String)>,
}

impl NodeOccupantInfo {
    fn is_occupied(&self) -> bool {
        self.parent.is_some() || !self.children.is_empty()
    }

    fn parent_uid(&self) -> Option<u64> {
        self.parent.as_ref().map(|(u, _)| *u)
    }

    fn first_child_uid(&self) -> Option<u64> {
        self.children.first().map(|(u, _)| *u)
    }

    fn describe(&self, uid: u64, node: &str) -> String {
        let mut links = Vec::new();
        if let Some((pu, pn)) = &self.parent {
            links.push(format!("parent uid {pu} node '{pn}' -> uid {uid} {node}"));
        }
        for (cu, cn) in &self.children {
            links.push(format!("uid {uid} {node} -> child uid {cu} node '{cn}'"));
        }
        format!(
            "{node} node of uid {uid} is occupied by {} connection(s): {}",
            links.len(),
            if links.is_empty() { "none".to_string() } else { links.join("; ") }
        )
    }

    fn detach_hint(&self, uid: u64) -> String {
        if let Some(cu) = self.first_child_uid() {
            format!("remove/detach child uid {cu} first")
        } else if let Some(pu) = self.parent_uid() {
            format!("detach the parent connection uid {pu} first (remove/move uid {uid})")
        } else {
            "no occupied connection".to_string()
        }
    }
}

/// Occupancy of a part's top/bottom node from both endpoints implied by craft connections:
/// the part's own link to its parent (via `attach_node`) and every child linked to this node
/// (via the child's `parent_node`). Non-axial node ids are ignored.
fn node_occupant_info(parts: &[Value], uid: u64, node: &str) -> NodeOccupantInfo {
    let mut info = NodeOccupantInfo::default();
    if let Some(p) = parts
        .iter()
        .find(|p| p.get("uid").and_then(|v| v.as_u64()) == Some(uid))
    {
        if let Some(pu) = p.get("parent").and_then(|v| v.as_u64()) {
            if p.get("attach_node").and_then(|v| v.as_str()) == Some(node) {
                let pn = p
                    .get("parent_node")
                    .and_then(|v| v.as_str())
                    .unwrap_or("?")
                    .to_string();
                info.parent = Some((pu, pn));
            }
        }
    }
    for q in parts {
        if q.get("parent").and_then(|v| v.as_u64()) == Some(uid)
            && q.get("parent_node").and_then(|v| v.as_str()) == Some(node)
        {
            let cu = q.get("uid").and_then(|v| v.as_u64()).unwrap_or(0);
            let cn = q
                .get("attach_node")
                .and_then(|v| v.as_str())
                .unwrap_or("?")
                .to_string();
            info.children.push((cu, cn));
        }
    }
    info
}

fn node_occupied(parts: &[Value], parent_uid: u64, node: &str, ignore_child: Option<u64>) -> bool {
    parts.iter().any(|p| {
        let pu = p.get("uid").and_then(|v| v.as_u64());
        if pu == ignore_child {
            return false;
        }
        p.get("parent").and_then(|v| v.as_u64()) == Some(parent_uid)
            && p.get("parent_node").and_then(|v| v.as_str()) == Some(node)
    })
}

fn choose_child_node(
    parent_node: &AttachmentNodeDef,
    child_nodes: &[AttachmentNodeDef],
    preferred: Option<&str>,
) -> Option<AttachmentNodeDef> {
    let compatible = |n: &AttachmentNodeDef| -> bool {
        parent_node.accepts.iter().any(|a| a == &n.interface_type)
            && parent_node.normal.dot(n.normal) < -0.5
    };
    if let Some(pref) = preferred {
        if let Some(n) = child_nodes.iter().find(|n| n.id == pref && compatible(n)) {
            return Some(n.clone());
        }
    }
    child_nodes
        .iter()
        .filter(|n| compatible(n))
        .min_by(|a, b| {
            a.position_m
                .norm_sq()
                .partial_cmp(&b.position_m.norm_sq())
                .unwrap_or(std::cmp::Ordering::Equal)
        })
        .cloned()
}

fn parse_position_local_m(req: &Value) -> Result<Option<crate::math::Vec3>, ApiError> {
    match req.get("position_local_m") {
        None | Some(Value::Null) => Ok(None),
        Some(v) => {
            let arr = v
                .as_array()
                .ok_or_else(|| err("invalid_request", "'position_local_m' must be [x, y, z]"))?;
            if arr.len() != 3 {
                return Err(err("invalid_request", "'position_local_m' must contain 3 numbers"));
            }
            let x = arr[0].as_f64().unwrap_or(f64::NAN);
            let y = arr[1].as_f64().unwrap_or(f64::NAN);
            let z = arr[2].as_f64().unwrap_or(f64::NAN);
            let p = crate::math::Vec3::new(x, y, z);
            if !p.is_finite() {
                return Err(err("invalid_request", "'position_local_m' must be finite numbers"));
            }
            Ok(Some(p))
        }
    }
}

fn subtree_uids(parts: &[Value], root: u64) -> std::collections::BTreeSet<u64> {
    let mut out = std::collections::BTreeSet::new();
    out.insert(root);
    let mut changed = true;
    while changed {
        changed = false;
        for p in parts {
            if let (Some(u), Some(par)) = (
                p.get("uid").and_then(|v| v.as_u64()),
                p.get("parent").and_then(|v| v.as_u64()),
            ) {
                if out.contains(&par) && out.insert(u) {
                    changed = true;
                }
            }
        }
    }
    out
}

fn filter_stage_plan_for_members(
    plan: &Value,
    members: &std::collections::BTreeSet<u64>,
) -> Value {
    let Some(stages) = plan.as_array() else {
        return plan.clone();
    };
    let mut out: Vec<Value> = Vec::new();
    for st in stages {
        let mut new_st = st.clone();
        if let Some(actions) = st.get("actions").and_then(|v| v.as_array()) {
            let mut kept_actions: Vec<Value> = Vec::new();
            for act in actions {
                let mut new_act = act.clone();
                let mut keep_action = true;
                if let Some(parts) = act.get("parts").and_then(|v| v.as_array()) {
                    let filtered: Vec<Value> = parts
                        .iter()
                        .filter(|v| v.as_u64().map(|u| members.contains(&u)).unwrap_or(false))
                        .cloned()
                        .collect();
                    if filtered.is_empty() && !parts.is_empty() {
                        keep_action = false;
                    }
                    new_act["parts"] = Value::Array(filtered);
                }
                if keep_action {
                    kept_actions.push(new_act);
                }
            }
            if kept_actions.is_empty() && !actions.is_empty() {
                continue;
            }
            new_st["actions"] = Value::Array(kept_actions);
        }
        new_st["index"] = json!(out.len());
        out.push(new_st);
    }
    Value::Array(out)
}

fn primary_uid_of_craft(craft: &Value) -> Option<u64> {
    if let Some(u) = craft.get("primary_uid").and_then(|v| v.as_u64()) {
        return Some(u);
    }
    let parts = craft.get("parts").and_then(|v| v.as_array())?;
    parts
        .iter()
        .find(|p| {
            p.get("parent").map(|v| v.is_null()).unwrap_or(true)
                && p.get("def").and_then(|v| v.as_str()) == Some("ctrl_uncrewed")
        })
        .or_else(|| {
            parts.iter().find(|p| {
                p.get("parent").map(|v| v.is_null()).unwrap_or(true)
                    && matches!(
                        p.get("def").and_then(|v| v.as_str()),
                        Some("capsule_mk2") | Some("ctrl_uncrewed")
                    )
            })
        })
        .or_else(|| {
            parts.iter().find(|p| {
                p.get("parent").map(|v| v.is_null()).unwrap_or(true)
                    && p.get("category").and_then(|v| v.as_str()) == Some("command")
            })
        })
        .or_else(|| parts.iter().find(|p| p.get("parent").map(|v| v.is_null()).unwrap_or(true)))
        .and_then(|p| p.get("uid").and_then(|v| v.as_u64()))
}

fn is_legacy_non_mvp_craft(parts: &[Value]) -> bool {
    !parts.is_empty()
        && !parts.iter().any(|p| {
            matches!(
                p.get("def").and_then(|v| v.as_str()),
                Some("ctrl_uncrewed") | Some("tank_steel_kerolox") | Some("engine_kerolox_liquid")
            )
        })
}

fn part_vec3(part: &Value, key: &str) -> Result<crate::math::Vec3, ApiError> {
    let arr = part
        .get(key)
        .and_then(|v| v.as_array())
        .ok_or_else(|| err("invalid_craft", format!("part.{key} must be [x,y,z]")))?;
    if arr.len() != 3 {
        return Err(err("invalid_craft", format!("part.{key} must have 3 numbers")));
    }
    let x = arr[0].as_f64().unwrap_or(f64::NAN);
    let y = arr[1].as_f64().unwrap_or(f64::NAN);
    let z = arr[2].as_f64().unwrap_or(f64::NAN);
    let v = crate::math::Vec3::new(x, y, z);
    if !v.is_finite() {
        return Err(err("invalid_craft", format!("part.{key} has non-finite components")));
    }
    Ok(v)
}

fn part_quat(part: &Value, key: &str) -> Result<Quat, ApiError> {
    if let Some(arr) = part.get(key).and_then(|v| v.as_array()) {
        if arr.len() == 4 {
            let w = arr[0].as_f64().unwrap_or(1.0);
            let x = arr[1].as_f64().unwrap_or(0.0);
            let y = arr[2].as_f64().unwrap_or(0.0);
            let z = arr[3].as_f64().unwrap_or(0.0);
            let q = Quat { w, x, y, z };
            if q.w.is_finite() && q.x.is_finite() && q.y.is_finite() && q.z.is_finite() {
                return Ok(q.normalize());
            }
        }
    }
    Ok(Quat::IDENTITY)
}

fn is_descendant(parts: &[Value], candidate: u64, ancestor: u64) -> bool {
    let mut cur = candidate;
    let mut guard = 0;
    while guard < parts.len() + 1 {
        let Some(p) = find_part(parts, cur) else {
            return false;
        };
        match p.get("parent").and_then(|v| v.as_u64()) {
            Some(parent) => {
                if parent == ancestor {
                    return true;
                }
                cur = parent;
            }
            None => return false,
        }
        guard += 1;
    }
    false
}

fn validate_property(def: &PartDef, key: &str, value: &Value) -> Result<(), ApiError> {
    let schema = def
        .build_property_schema()
        .ok_or_else(|| err("property_not_editable", format!("def '{}' has no editable properties", def.id)))?;
    let field = schema
        .iter()
        .find(|f| f.key == key)
        .ok_or_else(|| err("property_not_found", format!("property '{key}' not found on def '{}'", def.id)))?;
    if !field.editable {
        return Err(err(
            "property_not_editable",
            format!("property '{key}' on def '{}' is read-only", def.id),
        ));
    }
    if field.submit == "set_geometry" {
        return Err(err(
            "property_not_editable",
            format!(
                "property '{key}' on def '{}' must be changed via op 'set_geometry' (submit=set_geometry)",
                def.id
            ),
        ));
    }
    match field.kind.as_str() {
        "number" => {
            let n = value
                .as_f64()
                .filter(|x| x.is_finite())
                .ok_or_else(|| err("invalid_value", format!("property '{key}' must be a finite number")))?;
            if let Some(min) = field.min {
                if n < min - 1e-12 {
                    return Err(err("invalid_value", format!("property '{key}' must be >= {min}")));
                }
            }
            if let Some(max) = field.max {
                if n > max + 1e-12 {
                    return Err(err("invalid_value", format!("property '{key}' must be <= {max}")));
                }
            }
        }
        "string" => {
            if !value.is_string() {
                return Err(err("invalid_value", format!("property '{key}' must be a string")));
            }
        }
        "enum" => {
            let s = value
                .as_str()
                .ok_or_else(|| err("invalid_value", format!("property '{key}' must be a string enum")))?;
            if !field.options.iter().any(|o| o == s) {
                return Err(err("invalid_value", format!("property '{key}' must be one of {:?}", field.options)));
            }
        }
        other => {
            return Err(err(
                "property_not_editable",
                format!("property '{key}' kind '{other}' is not editable through craft-serve"),
            ));
        }
    }
    Ok(())
}

fn prune_stage_plan(craft: &mut Value, removed: &[u64]) -> bool {
    let Some(plan) = craft.get("stage_plan").cloned() else {
        return false;
    };
    if !plan.is_array() {
        return false;
    }
    // stage_plan may legitimately be absent/null when no stage machine is used.
    if plan.is_null() {
        return false;
    }
    let mut changed = false;
    let mut new_plan: Vec<Value> = Vec::new();
    for st in plan.as_array().cloned().unwrap_or_default() {
        let mut new_stage = st.clone();
        if let Some(actions) = new_stage.get_mut("actions").and_then(|v| v.as_array_mut()) {
            for act in actions.iter_mut() {
                if let Some(arr) = act.get_mut("parts").and_then(|v| v.as_array_mut()) {
                    let before = arr.len();
                    arr.retain(|v| v.as_u64().map(|u| !removed.contains(&u)).unwrap_or(false));
                    if arr.len() != before {
                        changed = true;
                    }
                }
            }
            let before_actions = actions.len();
            actions.retain(|a| {
                a.get("parts")
                    .and_then(|v| v.as_array())
                    .map(|arr| !arr.is_empty())
                    .unwrap_or(false)
            });
            if actions.len() != before_actions {
                changed = true;
            }
        }
        if new_stage
            .get("actions")
            .and_then(|v| v.as_array())
            .map(|a| !a.is_empty())
            .unwrap_or(false)
        {
            new_plan.push(new_stage);
        } else {
            changed = true;
        }
    }
    if changed {
        for (i, st) in new_plan.iter_mut().enumerate() {
            st["index"] = json!(i);
        }
        if let Some(obj) = craft.as_object_mut() {
            obj.insert("stage_plan".to_string(), Value::Array(new_plan));
        }
    }
    changed
}

fn normalize_craft(raw: Value) -> Result<Value, ApiError> {
    let mut craft = raw;
    if !craft.is_object() {
        return Err(err("invalid_craft", "craft must be a JSON object"));
    }
    let parts_in = craft
        .get("parts")
        .and_then(|v| v.as_array())
        .ok_or_else(|| err("invalid_craft", "craft.parts must be an array"))?
        .clone();
    if parts_in.is_empty() {
        return Err(err("invalid_craft", "craft.parts must be non-empty"));
    }
    let catalog = PartCatalog::builtin();
    // Determine the primary root candidate and its raw legacy position for old-format files
    // that only carry `pos`. Explicit primary_uid wins; otherwise prefer ctrl_uncrewed, then
    // controller/command, then first parentless part.
    let is_root = |p: &Value| p.get("parent").map(|v| v.is_null()).unwrap_or(p.get("parent").is_none());
    let explicit_primary = craft.get("primary_uid").and_then(|v| v.as_u64());
    let mut root_idx = parts_in
        .iter()
        .position(|p| explicit_primary.is_some() && p.get("uid").and_then(|v| v.as_u64()) == explicit_primary)
        .or_else(|| parts_in.iter().position(|p| is_root(p) && p.get("def").and_then(|v| v.as_str()) == Some("ctrl_uncrewed")))
        .or_else(|| {
            parts_in.iter().position(|p| {
                is_root(p)
                    && matches!(
                        p.get("def").and_then(|v| v.as_str()),
                        Some("capsule_mk2") | Some("ctrl_uncrewed")
                    )
            })
        })
        .or_else(|| {
            parts_in.iter().position(|p| {
                is_root(p)
                    && (p.get("kind").and_then(|v| v.as_str()) == Some("controller")
                        || p.get("category").and_then(|v| v.as_str()) == Some("command"))
            })
        })
        .or_else(|| parts_in.iter().position(|p| is_root(p)))
        .unwrap_or(0);
    if root_idx >= parts_in.len() {
        root_idx = 0;
    }
    let root_legacy = part_vec3(&parts_in[root_idx], "pos").unwrap_or(crate::math::Vec3::ZERO);

    let mut normalized: Vec<Value> = Vec::with_capacity(parts_in.len());
    let mut seen: std::collections::BTreeSet<u64> = std::collections::BTreeSet::new();
    for (i, p0) in parts_in.iter().enumerate() {
        let mut p = p0.clone();
        let uid = p.get("uid").and_then(|v| v.as_u64()).unwrap_or(i as u64);
        if !seen.insert(uid) {
            return Err(err("invalid_craft", format!("duplicate part uid {uid}")));
        }
        p["uid"] = json!(uid);
        let leg_pos = part_vec3(&p, "pos").unwrap_or_else(|_| {
            if p.get("position_local_m").is_some() { crate::math::Vec3::ZERO } else { crate::math::Vec3::ZERO }
        });
        if !leg_pos.is_finite() {
            return Err(err("invalid_craft", format!("part uid {uid} has non-finite pos")));
        }
        let local_v4 = if let Some(arr) = p.get("position_local_m").and_then(|v| v.as_array()) {
            if arr.len() != 3 { return Err(err("invalid_craft", format!("part uid {uid} position_local_m must be [x,y,z]"))); }
            let v = crate::math::Vec3::new(
                arr[0].as_f64().unwrap_or(f64::NAN),
                arr[1].as_f64().unwrap_or(f64::NAN),
                arr[2].as_f64().unwrap_or(f64::NAN),
            );
            if !v.is_finite() { return Err(err("invalid_craft", format!("part uid {uid} has non-finite position_local_m"))); }
            v
        } else {
            v4::legacy_to_v4(leg_pos - root_legacy)
        };
        let def_id = p.get("def").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let def = catalog.get(&def_id).map_err(|e| err("invalid_def", e))?.clone();
        if !p.get("kind").map(|v| v.is_string()).unwrap_or(false) || p.get("kind").and_then(|v| v.as_str()) == Some("") {
            p["kind"] = json!(def.kind);
        }
        p["mvp_visible"] = json!(def.mvp_visible);
        if !p.get("name").map(|v| v.is_string()).unwrap_or(false) {
            p["name"] = json!(def.name);
        }
        if !p.get("category").map(|v| v.is_string()).unwrap_or(false) {
            p["category"] = json!(def.category);
        }
        if !p.get("role").map(|v| v.is_string()).unwrap_or(false) {
            p["role"] = json!(def.role());
        }
        if p.get("fill").and_then(|v| v.as_f64()).is_none() {
            p["fill"] = json!(1.0);
        }
        let is_engine = def.kind == "engine" || def.role() == "engine";
        if is_engine {
            if p.get("max_gimbal_deg").and_then(|v| v.as_f64()).is_none() {
                p["max_gimbal_deg"] = json!(def.engine.as_ref().map(|e| e.gimbal_max_deg).unwrap_or(8.0));
            }
            if p.get("nozzle_length_m").and_then(|v| v.as_f64()).is_none() {
                p["nozzle_length_m"] = json!(def.nozzle_length_m.max(0.78));
            }
            if p.get("gimbal_rate_deg_s").and_then(|v| v.as_f64()).is_none() {
                p["gimbal_rate_deg_s"] = json!(def.engine.as_ref().map(|e| e.gimbal_max_rate_deg_s).unwrap_or(18.0));
            }
            if p.get("min_throttle").and_then(|v| v.as_f64()).is_none() {
                p["min_throttle"] = json!(def.engine.as_ref().map(|e| e.min_throttle).unwrap_or(0.05));
            }
            let l = p.get("nozzle_length_m").and_then(|v| v.as_f64()).unwrap_or(0.78);
            if !(0.30..=2.00).contains(&l) {
                return Err(err("invalid_geometry", "nozzle_length_m out of range 0.30..2.00"));
            }
            let h = def.base_height_m.max(0.05) + l;
            p["height_m"] = json!(h);
            if p.get("r_bottom_m").and_then(|v| v.as_f64()).is_none() {
                p["r_bottom_m"] = json!(def.shape.as_ref().map(|s| s.r_bottom_m).unwrap_or(def.size.x * 0.5));
            }
            if p.get("r_top_m").and_then(|v| v.as_f64()).is_none() {
                p["r_top_m"] = json!(def.shape.as_ref().map(|s| s.r_top_m).unwrap_or(def.size.y * 0.5));
            }
            p["size"] = json!([p.get("size").and_then(|v| v.as_array()).and_then(|a| a.first()).and_then(|v| v.as_f64()).unwrap_or(def.size.x), p.get("size").and_then(|v| v.as_array()).and_then(|a| a.get(1)).and_then(|v| v.as_f64()).unwrap_or(def.size.y), h]);
        } else if def.mvp_visible {
            if let Some(sh) = def.shape.clone() {
                let (mut rb, mut rt, mut h) = part_geometry(&p, &def);
                for (k, dst) in [("r_bottom_m", &mut rb), ("r_top_m", &mut rt), ("height_m", &mut h)] {
                    if let Some(v) = p.get(k) {
                        if !v.is_null() {
                            let n = v.as_f64().ok_or_else(|| err("invalid_geometry", format!("'{k}' must be a number")))?;
                            if !n.is_finite() { return Err(err("invalid_geometry", format!("'{k}' must be finite"))); }
                            *dst = n;
                        }
                    }
                }
                if rb < sh.r_min_m || rb > sh.r_max_m || rt < sh.r_min_m || rt > sh.r_max_m {
                    return Err(err("invalid_geometry", format!("radius out of range {}..{}", sh.r_min_m, sh.r_max_m)));
                }
                if h < sh.height_min_m || h > sh.height_max_m {
                    return Err(err("invalid_geometry", format!("height out of range {}..{}", sh.height_min_m, sh.height_max_m)));
                }
                apply_part_geometry(&mut p, &def, rb, rt, h);
            }
        } else {
            let (rb, rt, h) = part_geometry(&p, &def);
            apply_part_geometry(&mut p, &def, rb, rt, h);
        }
        if p.get("color").and_then(|v| v.as_str()).is_none() {
            p["color"] = json!(default_color_for_kind(&def.kind));
        }
        p["position_local_m"] = json!(local_v4.to_array());
        p["pos"] = json!(v4::v4_to_legacy(local_v4).to_array());
        normalized.push(p);
    }
    normalized.sort_by_key(|p| p.get("uid").and_then(|v| v.as_u64()).unwrap_or(0));
    // Validate parent uids and acyclicity.
    for p in &normalized {
        if let Some(par) = p.get("parent").and_then(|v| v.as_u64()) {
            let own = p.get("uid").and_then(|v| v.as_u64()).unwrap_or(u64::MAX);
            if !seen.contains(&par) || par == own {
                return Err(err("invalid_craft", format!("part uid {own} references invalid parent uid {par}")));
            }
            if is_descendant(&normalized, par, own) {
                return Err(err("invalid_craft", "craft part graph contains a cycle"));
            }
        }
    }
    // v5 primary controller selection: explicit primary_uid wins, else first parentless
    // ctrl_uncrewed, else controller/command root, else first parentless part. Additional
    // parentless parts are allowed as free assembly roots.
    let mvp_craft = normalized
        .iter()
        .any(|p| p.get("mvp_visible").and_then(|v| v.as_bool()).unwrap_or(false));
    let primary_part = explicit_primary
        .and_then(|u| normalized.iter().find(|p| p.get("uid").and_then(|v| v.as_u64()) == Some(u)))
        .or_else(|| {
            normalized.iter().find(|p| {
                p.get("parent").map(|v| v.is_null()).unwrap_or(p.get("parent").is_none())
                    && p.get("def").and_then(|v| v.as_str()) == Some("ctrl_uncrewed")
            })
        })
        .or_else(|| {
            normalized.iter().find(|p| {
                let is_r = p.get("parent").map(|v| v.is_null()).unwrap_or(p.get("parent").is_none());
                let def = p.get("def").and_then(|v| v.as_str()).unwrap_or("");
                let kind = p.get("kind").and_then(|v| v.as_str()).unwrap_or("");
                is_r && (kind == "controller" || kind == "command" || def == "capsule_mk2")
            })
        })
        .or_else(|| {
            normalized
                .iter()
                .find(|p| p.get("parent").map(|v| v.is_null()).unwrap_or(p.get("parent").is_none()))
        })
        .ok_or_else(|| err("invalid_controller", "craft has no root/controller part"))?;
    let primary_uid = primary_part
        .get("uid")
        .and_then(|v| v.as_u64())
        .unwrap_or(0);
    if primary_part.get("parent").and_then(|v| v.as_u64()).is_some() {
        return Err(err(
            "invalid_controller",
            format!("primary_uid {primary_uid} must be a root part (parent=null)"),
        ));
    }
    if mvp_craft {
        let pdef = primary_part.get("def").and_then(|v| v.as_str()).unwrap_or("");
        let pkind = primary_part.get("kind").and_then(|v| v.as_str()).unwrap_or("");
        let pcat = primary_part.get("category").and_then(|v| v.as_str()).unwrap_or("");
        if pdef != "ctrl_uncrewed" && pkind != "controller" && pcat != "command" {
            return Err(err("invalid_controller", "new MVP craft primary part must be a controller part"));
        }
        if pdef != "ctrl_uncrewed" && catalog.get(pdef).map(|d| d.kind != "controller").unwrap_or(true) {
            return Err(err("invalid_controller", "new MVP craft must contain a valid ctrl_uncrewed primary controller"));
        }
    }
    craft["primary_uid"] = json!(primary_uid);
    // Infer missing attachment node ids from v4 geometry; explicit valid nodes are kept.
    let mut updates: Vec<(usize, String, String)> = Vec::new();
    for i in 0..normalized.len() {
        let parent_uid = normalized[i].get("parent").and_then(|v| v.as_u64());
        if parent_uid.is_none() {
            normalized[i]["parent_node"] = Value::Null;
            normalized[i]["attach_node"] = Value::Null;
            continue;
        }
        let pu = parent_uid.unwrap();
        let pi = normalized
            .iter()
            .position(|p| p.get("uid").and_then(|v| v.as_u64()) == Some(pu))
            .ok_or_else(|| err("invalid_craft", format!("parent uid {pu} not found")))?;
        let pdef = catalog.get(normalized[pi].get("def").and_then(|v| v.as_str()).unwrap_or("")).map_err(|e| err("invalid_def", e))?.clone();
        let cdef = catalog.get(normalized[i].get("def").and_then(|v| v.as_str()).unwrap_or("")).map_err(|e| err("invalid_def", e))?.clone();
        let pnodes = v4_nodes_for_part(&normalized[pi], &pdef);
        let cnodes = v4_nodes_for_part(&normalized[i], &cdef);
        let existing_pn = normalized[i].get("parent_node").and_then(|v| v.as_str()).map(|s| s.to_string());
        let existing_cn = normalized[i].get("attach_node").and_then(|v| v.as_str()).map(|s| s.to_string());
        let (pn, cn) = infer_node_pair(
            &pnodes,
            &cnodes,
            part_position_local(&normalized[pi]),
            part_position_local(&normalized[i]),
            exist_valid(&pnodes, &cnodes, existing_pn.as_deref(), existing_cn.as_deref()),
        )
        .ok_or_else(|| {
            err(
                "incompatible_interface",
                format!("cannot infer a compatible node pair for uid {} -> parent uid {pu}", normalized[i]["uid"]),
            )
        })?;
        updates.push((i, pn, cn));
    }
    for (i, pn, cn) in updates {
        normalized[i]["parent_node"] = json!(pn);
        normalized[i]["attach_node"] = json!(cn);
    }
    craft["parts"] = Value::Array(normalized);
    craft["connections"] = json!(build_connections(&craft["parts"]));
    // v4 MVP crafts get a usable default stage plan (ignite all engines in stage 0)
    // when no explicit plan already references an engine. Explicit user plans are preserved.
    let mvp = craft["parts"].as_array().map(|a| a.iter().any(|p| p.get("mvp_visible").and_then(|v| v.as_bool()).unwrap_or(false))).unwrap_or(false);
    if mvp {
        let primary_members = subtree_uids(craft["parts"].as_array().map(|a| a.as_slice()).unwrap_or(&[]), primary_uid);
        let engines: Vec<u64> = craft["parts"].as_array().unwrap().iter().filter(|p| p.get("kind").and_then(|v| v.as_str()) == Some("engine")).filter_map(|p| p.get("uid").and_then(|v| v.as_u64())).filter(|u| primary_members.contains(u)).collect();
        if !engines.is_empty() {
            let plan_refs_engine = craft.get("stage_plan").and_then(|v| v.as_array()).map(|stages| stages.iter().any(|st| st.get("actions").and_then(|a| a.as_array()).map(|acts| acts.iter().any(|act| act.get("parts").and_then(|p| p.as_array()).map(|ps| ps.iter().filter_map(|u| u.as_u64()).any(|u| engines.contains(&u))).unwrap_or(false))).unwrap_or(false))).unwrap_or(false);
            if !plan_refs_engine {
                let stages = json!([{ "index": 0, "parts": engines }]);
                let actions = json!([{ "type": "ignite_engines", "parts": engines, "label": "点火 主发动机" }]);
                craft["stages"] = stages;
                craft["stage_plan"] = json!([{ "index": 0, "name": "第一级", "actions": actions }]);
            } else if craft.get("stages").and_then(|v| v.as_array()).map(|a| a.is_empty()).unwrap_or(true) {
                craft["stages"] = json!([{ "index": 0, "parts": engines }]);
            }
        }
    }
    // Package metadata expected by `pcw.craft/1` consumers (UI / pcwformats).
    if !craft.get("name").and_then(|v| v.as_str()).map(|s| !s.is_empty()).unwrap_or(false) {
        craft["name"] = json!("mvp_craft");
    }
    if !craft.get("label").and_then(|v| v.as_str()).map(|s| !s.is_empty()).unwrap_or(false) {
        craft["label"] = json!("MVP 载具");
    }
    if !craft.get("source").map(|v| v.is_object()).unwrap_or(false) {
        craft["source"] = json!({"kind": "native", "adapter": "craft-serve", "version": 1});
    }
    craft["axes"] = json!("pcw_body_z_down"); // legacy coordinate alias; v4 fields are craft-local
    craft["units"] = json!("m,kg,s");
    if !craft.get("warnings").map(|v| v.is_array()).unwrap_or(false) {
        craft["warnings"] = json!([]);
    }
    Ok(craft)
}

fn exist_valid(pnodes: &[AttachmentNodeDef], cnodes: &[AttachmentNodeDef], pn: Option<&str>, cn: Option<&str>) -> Option<(String, String)> {
    let pn = pn?;
    let cn = cn?;
    let p = pnodes.iter().find(|n| n.id == pn)?;
    let c = cnodes.iter().find(|n| n.id == cn)?;
    if p.accepts.iter().any(|a| a == &c.interface_type) && p.normal.dot(c.normal) < -0.5 {
        Some((pn.to_string(), cn.to_string()))
    } else {
        None
    }
}

fn infer_node_pair(
    pnodes: &[AttachmentNodeDef],
    cnodes: &[AttachmentNodeDef],
    parent_pos: crate::math::Vec3,
    child_pos: crate::math::Vec3,
    preferred: Option<(String, String)>,
) -> Option<(String, String)> {
    if let Some(p) = preferred {
        return Some(p);
    }
    // 1. Exact geometric match (supports interior concentric mounts and arbitrary stacks).
    let mut best: Option<(f64, String, String)> = None;
    for pn in pnodes {
        for cn in cnodes {
            if !pn.accepts.iter().any(|a| a == &cn.interface_type) {
                continue;
            }
            if pn.normal.dot(cn.normal) >= -0.5 {
                continue;
            }
            let ideal = parent_pos + pn.position_m - cn.position_m;
            let residual = (ideal - child_pos).norm();
            if residual <= 0.05 {
                let better = match &best {
                    Some((b, _, _)) => residual < *b,
                    None => true,
                };
                if better {
                    best = Some((residual, pn.id.clone(), cn.id.clone()));
                }
            }
        }
    }
    if let Some((_, p, c)) = best {
        return Some((p, c));
    }
    // 2. Directional fallback: child below parent (-Y in craft-local) -> bottom/top.
    let dy = child_pos.y - parent_pos.y;
    let prefer_parent = if dy <= 0.0 { "bottom" } else { "top" };
    let prefer_child = if dy <= 0.0 { "top" } else { "bottom" };
    for (pn_id, cn_id) in [(prefer_parent, prefer_child), ("bottom", "top"), ("top", "bottom")] {
        if let (Some(pn), Some(cn)) = (
            pnodes.iter().find(|n| n.id == pn_id),
            cnodes.iter().find(|n| n.id == cn_id),
        ) {
            if pn.accepts.iter().any(|a| a == &cn.interface_type) && pn.normal.dot(cn.normal) < -0.5 {
                return Some((pn.id.clone(), cn.id.clone()));
            }
        }
    }
    None
}

fn build_connections(parts: &Value) -> Value {
    let mut out = Vec::new();
    if let Some(arr) = parts.as_array() {
        for p in arr {
            let Some(parent) = p.get("parent").and_then(|v| v.as_u64()) else {
                continue;
            };
            let Some(child) = p.get("uid").and_then(|v| v.as_u64()) else {
                continue;
            };
            let pnode = p.get("parent_node").and_then(|v| v.as_str()).unwrap_or("");
            let cnode = p.get("attach_node").and_then(|v| v.as_str()).unwrap_or("");
            let ctype = if cnode == "mount" || pnode == "interior" {
                "interior"
            } else {
                "stack"
            };
            out.push(json!({
                "parent_uid": parent,
                "parent_node": pnode,
                "child_uid": child,
                "child_node": cnode,
                "kind": ctype,
                "type": ctype,
            }));
        }
    }
    Value::Array(out)
}

fn default_launch_package(craft: Value) -> Value {
    json!({
        "format": "pcw.craft/1",
        "craft": craft,
        "scenario": {
            "name": "craft_launch",
            "description": "Default Earth launch-pad scenario for a pcw.craft/1 craft (v3 rigid-body ground).",
            "dt_core": 0.05,
            "root_name": "SSB",
            "root_mu": 0.0,
            "time_mode": "single_player",
            "initial_time_scale": 1.0,
            "min_time_scale": null,
            "per_tick_budget_us": null,
            "seed": 0,
            "rebase_threshold": 100000000.0,
            "history": {"enabled": false, "interval_ticks": 100, "max_frames": 64},
            "granted": [],
            "frames": [{
                "name": "Earth",
                "kind": "planet",
                "parent": null,
                "mu": 398600441800000.0,
                "radius": EARTH_RADIUS_M,
                "soi_radius": 924000000.0,
                "pos": {"x": 0.0, "y": 0.0, "z": 0.0},
                "vel": {"x": 0.0, "y": 0.0, "z": 0.0},
                "rotation_rate": 0.0
            }],
            "domains": {
                "atmosphere": {
                    "body": "Earth",
                    "rho0": 1.225,
                    "scale_height": 8500.0,
                    "top_altitude": 200000.0,
                    "cd": 0.0,
                    "cl": 0.0,
                    "area": 1.0,
                    "sea_level_pressure_pa": 101325.0,
                    "aero_model": "full",
                    "aero_damping_coeff": 0.55
                },
                "flight_control": {
                    "enabled": true,
                    "allow_ground_rotation": false,
                    "natural_frequency_rad_s": 2.2,
                    "damping_ratio": 0.9,
                    "max_target_rate_deg_s": 15.0,
                    "attitude_error_limit_deg": 30.0,
                    "max_desired_angular_rate_deg_s": 45.0,
                    "tvc_max_gimbal_angle_deg": 8.0,
                    "tvc_max_gimbal_rate_deg_s": 20.0,
                    "tvc_actuator_time_constant_s": 0.08,
                    "tvc_min_thrust_fraction": 0.03,
                    "rcs_torque_nm": {"x": 12000.0, "y": 12000.0, "z": 4000.0},
                    "rcs_response_time_s": 0.08,
                    "integral_time_constant_s": 2.0,
                    "integral_limit_rad_s": 0.8,
                    "step_ticks": 1
                },
                "ground": {
                    "body": "Earth",
                    "collision_model": "rigid_body",
                    "friction_mu": 0.3,
                    "landed_speed_threshold": 5.0,
                    "restitution": 0.0,
                    "step_ticks": 1
                },
                "orbit": {"include_perturbations": false, "integrator": "rk4", "step_ticks": 1},
                "propulsion": {"step_ticks": 1},
                "structure": {"step_ticks": 1},
                "thermal": {"max_internal_dt": 0.5, "step_ticks": 10}
            },
            "entities": [{
                "name": "Craft",
                "kind": "vessel",
                "frame": "Earth",
                "pos": {"x": EARTH_RADIUS_M, "y": 0.0, "z": 0.0},
                "vel": {"x": 0.0, "y": 0.0, "z": 0.0},
                "attitude": {"w": 0.7071067811865476, "x": 0.0, "y": -0.7071067811865476, "z": 0.0},
                "ang_vel": {"x": 0.0, "y": 0.0, "z": 0.0},
                "mass": null,
                "dry_mass": null,
                "inertia_diag": null,
                "resources": {},
                "parts": [],
                "engine": null,
                "throttle": 0.0,
                "tags": {"contact_radius": "0"},
                "landed": false
            }],
            "commands": []
        }
    })
}

fn wrap_craft_in_default_package(craft: Value) -> Value {
    default_launch_package(craft)
}

fn fmt_num(x: f64) -> f64 {
    let r = (x * 1e9).round() / 1e9;
    if r == 0.0 { 0.0 } else { r }
}

/// Rebuild the embedded scenario from the craft graph, run the real core analysis pipeline,
/// and return (updated package, CraftAnalysis, validation).
fn sync_and_analyze(
    craft: &mut Value,
    base_pkg: &Value,
    pending_warnings: &[String],
) -> Result<(Value, Value, Value), String> {
    let catalog = PartCatalog::builtin();
    let parts = craft
        .get("parts")
        .and_then(|v| v.as_array())
        .cloned()
        .ok_or_else(|| "craft.parts must be an array".to_string())?;
    if parts.is_empty() {
        return Err("craft has no parts".to_string());
    }
    let primary_uid = primary_uid_of_craft(craft)
        .ok_or_else(|| "craft has no primary_uid/root part".to_string())?;
    craft["primary_uid"] = json!(primary_uid);
    let primary_members = subtree_uids(&parts, primary_uid);
    let mut uid_to_index: std::collections::BTreeMap<u64, usize> = std::collections::BTreeMap::new();
    for (i, p) in parts.iter().enumerate() {
        let uid = p
            .get("uid")
            .and_then(|v| v.as_u64())
            .ok_or_else(|| format!("craft.parts[{i}].uid missing"))?;
        uid_to_index.insert(uid, i);
    }
    // Build scenario part placements. v4 craft-local positions are converted once into the
    // internal legacy coordinate frame used for physics/scenario serialization.
    let mut placements = Vec::with_capacity(parts.len());
    for (i, p) in parts.iter().enumerate() {
        let uid = p.get("uid").and_then(|v| v.as_u64()).unwrap_or(i as u64);
        let local_v4 = part_position_local(p);
        let pos = v4::v4_to_legacy(local_v4);
        let fill = p.get("fill").and_then(|v| v.as_f64()).unwrap_or(1.0);
        if !(0.0..=1.0).contains(&fill) || !fill.is_finite() {
            return Err(format!("craft.parts[{i}].fill must be in [0,1]"));
        }
        let parent_idx = p
            .get("parent")
            .and_then(|v| v.as_u64())
            .map(|pu| {
                uid_to_index
                    .get(&pu)
                    .copied()
                    .ok_or_else(|| format!("part uid {uid} parent uid {pu} missing"))
            })
            .transpose()?;
        let def_id = p.get("def").and_then(|v| v.as_str()).unwrap_or("");
        let def = catalog.get(def_id)?;
        let (rb, rt, h) = part_geometry(p, def);
        let mut pl = json!({
            "def": def_id,
            "pos": {"x": pos.x, "y": pos.y, "z": pos.z},
            "position_local_m": {"x": local_v4.x, "y": local_v4.y, "z": local_v4.z},
            "fill": fill,
            "parent": parent_idx,
            "uid": uid,
            "r_bottom_m": rb,
            "r_top_m": rt,
            "height_m": h,
            "color": p.get("color").and_then(|v| v.as_str()).unwrap_or(default_color_for_kind(&def.kind)),
        });
        if let Some(pn) = p.get("parent_node").and_then(|v| v.as_str()) {
            pl["parent_node"] = json!(pn);
        }
        if let Some(cn) = p.get("attach_node").and_then(|v| v.as_str()) {
            pl["attach_node"] = json!(cn);
        }
        for key in ["max_gimbal_deg", "nozzle_length_m", "gimbal_rate_deg_s", "min_throttle"] {
            if let Some(v) = p.get(key) {
                if !v.is_null() {
                    pl[key] = v.clone();
                }
            }
        }
        placements.push(pl);
    }
    let parsed_placements: Vec<crate::builder::PartPlacement> = placements
        .iter()
        .cloned()
        .map(serde_json::from_value)
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| format!("placement parse: {e}"))?;
    let assembly = crate::builder::build_assembly(&parsed_placements, &catalog)?;
    let mut total_mass = 0.0_f64;
    let mut weighted_com = crate::math::Vec3::ZERO;
    let mut primary_mass = 0.0_f64;
    let mut primary_weighted = crate::math::Vec3::ZERO;
    let mut primary_corners: Vec<crate::math::Vec3> = Vec::new();
    let mut bounds_min = crate::math::Vec3::new(f64::INFINITY, f64::INFINITY, f64::INFINITY);
    let mut bounds_max = crate::math::Vec3::new(f64::NEG_INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    let mut rotated_corners: Vec<crate::math::Vec3> = Vec::new();
    for (i, p) in placements.iter().enumerate() {
        let pl: &crate::builder::PartPlacement = &parsed_placements[i];
        let mass = assembly
            .parts
            .get(i)
            .map(|ap| ap.mass)
            .unwrap_or(pl.fill * 1.0 + 1.0);
        let pos = crate::math::Vec3::new(pl.pos.x, pl.pos.y, pl.pos.z);
        let rot = parts[i]
            .get("rot")
            .map(|_| part_quat(&parts[i], "rot"))
            .transpose()
            .map_err(|e| e.message)?
            .unwrap_or(crate::math::Quat::IDENTITY);
        let is_primary_part = parts[i]
            .get("uid")
            .and_then(|v| v.as_u64())
            .map(|u| primary_members.contains(&u))
            .unwrap_or(false);
        total_mass += mass;
        weighted_com += pos * mass;
        if is_primary_part {
            primary_mass += mass;
            primary_weighted += pos * mass;
        }
        let ap = assembly.parts.get(i);
        let (sx, sy, sz) = ap
            .map(|ap| (ap.size.x * 0.5, ap.size.y * 0.5, ap.size.z * 0.5))
            .unwrap_or((0.5, 0.5, 0.5));
        for ix in [-1.0, 1.0] {
            for iy in [-1.0, 1.0] {
                for iz in [-1.0, 1.0] {
                    let corner = pos + rot.rotate_vec(crate::math::Vec3::new(ix * sx, iy * sy, iz * sz));
                    bounds_min = crate::math::Vec3::new(
                        bounds_min.x.min(corner.x),
                        bounds_min.y.min(corner.y),
                        bounds_min.z.min(corner.z),
                    );
                    bounds_max = crate::math::Vec3::new(
                        bounds_max.x.max(corner.x),
                        bounds_max.y.max(corner.y),
                        bounds_max.z.max(corner.z),
                    );
                    rotated_corners.push(corner);
                    if is_primary_part {
                        primary_corners.push(corner);
                    }
                }
            }
        }
        let _ = p;
    }
    let com = if total_mass > 0.0 {
        weighted_com / total_mass
    } else {
        crate::math::Vec3::ZERO
    };
    let primary_com = if primary_mass > 0.0 {
        primary_weighted / primary_mass
    } else {
        com
    };
    let mut contact_radius = 0.0_f64;
    for c in &primary_corners {
        contact_radius = contact_radius.max(c.z - primary_com.z);
    }
    contact_radius = contact_radius.max(0.0);
    craft["com"] = json!([fmt_num(com.x), fmt_num(com.y), fmt_num(com.z)]);
    craft["bounds_min"] = json!([fmt_num(bounds_min.x), fmt_num(bounds_min.y), fmt_num(bounds_min.z)]);
    craft["bounds_max"] = json!([fmt_num(bounds_max.x), fmt_num(bounds_max.y), fmt_num(bounds_max.z)]);
    craft["contact_radius_m"] = json!(fmt_num(contact_radius));
    craft["entity_id"] = json!(1);
    craft["coordinate_system"] = json!("craft_local");
    craft["connections"] = build_connections(&craft["parts"]);
    let mut pkg = base_pkg.clone();
    pkg["format"] = json!("pcw.craft/1");
    pkg["craft"] = craft.clone();
    let frame_radius = {
        let scenario_ref = pkg.get("scenario");
        let ent_frame = scenario_ref
            .and_then(|s| s.get("entities"))
            .and_then(|v| v.as_array())
            .and_then(|a| a.first())
            .and_then(|e| e.get("frame"))
            .and_then(|v| v.as_str())
            .unwrap_or("Earth")
            .to_string();
        scenario_ref
            .and_then(|s| s.get("frames"))
            .and_then(|v| v.as_array())
            .and_then(|frames| {
                frames
                    .iter()
                    .find(|f| f.get("name").and_then(|v| v.as_str()) == Some(ent_frame.as_str()))
                    .or_else(|| frames.first())
            })
            .and_then(|f| f.get("radius"))
            .and_then(|r| r.as_f64())
            .unwrap_or(EARTH_RADIUS_M)
    };
    let scenario = pkg
        .get_mut("scenario")
        .ok_or_else(|| "package.scenario missing".to_string())?;
    let entity = scenario
        .get_mut("entities")
        .and_then(|v| v.as_array_mut())
        .and_then(|a| a.get_mut(0))
        .ok_or_else(|| "scenario.entities[0] missing".to_string())?;
    entity["kind"] = json!("vessel");
    if entity.get("frame").is_none() {
        entity["frame"] = json!("Earth");
    }
    if let Some(label) = craft.get("label").and_then(|v| v.as_str()) {
        entity["name"] = json!(label);
    }
    entity["parts"] = Value::Array(placements);
    entity["primary_uid"] = json!(primary_uid);
    if let Some(plan) = craft.get("stage_plan") {
        if plan.is_null() {
            entity.as_object_mut().map(|o| o.remove("stage_plan"));
        } else {
            // Runtime stage plan only addresses parts in the primary assembly; free assemblies
            // never receive staging commands. The craft document keeps its full plan.
            entity["stage_plan"] = filter_stage_plan_for_members(plan, &primary_members);
        }
    } else {
        entity.as_object_mut().map(|o| o.remove("stage_plan"));
    }
    if !entity.get("tags").map(|v| v.is_object()).unwrap_or(false) {
        entity["tags"] = json!({});
    }
    entity["tags"]["contact_radius"] = json!(format!("{:.9}", contact_radius).trim_end_matches('0').trim_end_matches('.').to_string());
    entity["pos"] = json!({"x": frame_radius + contact_radius, "y": 0.0, "z": 0.0});
    let sc_value = scenario.clone();
    let sc: Scenario = serde_json::from_value(sc_value).map_err(|e| format!("scenario parse: {e}"))?;
    let sim = Simulation::new(&sc).map_err(|e| format!("simulation init: {e}"))?;
    let analysis = sim.craft_analysis(1).map_err(|e| format!("craft analysis: {e}"))?;

    let mut warnings: Vec<String> = Vec::new();
    for w in pending_warnings {
        warnings.push(w.clone());
    }
    if let Some(existing) = craft.get("warnings").and_then(|v| v.as_array()) {
        for w in existing {
            if let Some(s) = w.as_str() {
                warnings.push(s.to_string());
            }
        }
    }
    if let Some(arr) = analysis
        .get("validation")
        .and_then(|v| v.get("warnings"))
        .and_then(|v| v.as_array())
    {
        for w in arr {
            let found = if let Some(s) = w.as_str() {
                Some(s.to_string())
            } else if let Some(obj) = w.as_object() {
                obj.get("code").and_then(|v| v.as_str()).map(|code| {
                    let msg = obj.get("message").and_then(|v| v.as_str()).unwrap_or("");
                    if msg.is_empty() { code.to_string() } else { format!("{code}: {msg}") }
                })
            } else {
                None
            };
            if let Some(s) = found {
                if !warnings.iter().any(|x| x == &s) {
                    warnings.push(s);
                }
            }
        }
    }
    // Lightweight additional core checks (non-fatal).
    let engine_count = analysis.get("engine_count").and_then(|v| v.as_u64()).unwrap_or(0);
    if engine_count == 0 {
        warnings.push("no_engine: craft has no engine part".to_string());
    }
    let has_command = parts.iter().any(|p| {
        let uid = p.get("uid").and_then(|v| v.as_u64()).unwrap_or(u64::MAX);
        if !primary_members.contains(&uid) {
            return false;
        }
        let did = p.get("def").and_then(|v| v.as_str()).unwrap_or("");
        catalog
            .get(did)
            .map(|d| d.kind == "controller" || d.role() == "controller" || d.category == "command")
            .unwrap_or(false)
    });
    if !has_command {
        warnings.push("no_command_part: craft has no command part".to_string());
    }
    warnings.sort();
    warnings.dedup();
    let validation = json!({"errors": [], "warnings": warnings});
    Ok((pkg, analysis, validation))
}

/// Write an API error JSON line for CLI pre-flight failures.
pub fn error_json(id: Value, code: &str, message: &str, revision: u64) -> Value {
    json!({"id": id, "ok": false, "revision": revision, "error": {"code": code, "message": message}})
}

/// Utility for tests/headless: path display helper.
pub fn path_display(p: &Path) -> String {
    p.display().to_string()
}