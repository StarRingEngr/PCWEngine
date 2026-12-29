//! v3 headless craft editing service (`pcw-headless craft-serve`).
//!
//! A small JSON-Lines state machine that edits a native `pcw.craft/1` package through part
//! attachment nodes, keeps stable part uids/connections, maintains an undo/redo stack and
//! re-runs the exact same `Scenario` -> `Simulation::craft_analysis` path used by the runtime
//! `serve` protocol after every successful mutation.

use crate::builder::{AttachmentNodeDef, PartCatalog, PartDef};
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
        let result = match op.as_str() {
            "open" => self.op_open(&req),
            "get_state" => self.op_get_state(),
            "add_part" => self.op_add_part(&req),
            "move_part" => self.op_move_part(&req),
            "remove_part" => self.op_remove_part(&req),
            "set_property" => self.op_set_property(&req),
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

    fn commit(&mut self, mut candidate: Value, error_code: &'static str) -> Result<Value, ApiError> {
        let base = self
            .base_package
            .as_ref()
            .ok_or_else(|| err("no_craft", "no craft is open"))?
            .clone();
        let pending = std::mem::take(&mut self.pending_warnings);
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
        // ensure no collision
        while parts
            .iter()
            .any(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(new_uid))
        {
            new_uid += 1;
        }
        let mut new_part = json!({
            "uid": new_uid,
            "def": def.id,
            "name": def.name,
            "category": def.category,
            "role": def.role(),
            "stage": Value::Null,
            "pos": [0.0, 0.0, 0.0],
            "rot": [1.0, 0.0, 0.0, 0.0],
            "size": def.size.to_array(),
            "fill": 1.0,
            "render": def.role() != "crew",
            "crew": if def.role() == "crew" { 1 } else { 0 },
            "parent": Value::Null,
            "parent_node": Value::Null,
            "attach_node": Value::Null,
            "source_ref": {"created_by": "craft-serve"},
        });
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
        let attach = req.get("attach_to").filter(|v| !v.is_null());
        if let Some(attach) = attach {
            let uid = req_u64(attach, "uid")?;
            let node_id = req_str(attach, "node")?;
            let parent = find_part(&parts, uid)
                .ok_or_else(|| err("not_found", format!("parent part uid {uid} not found")))?;
            let parent_def_id = parent.get("def").and_then(|v| v.as_str()).unwrap_or("");
            let parent_def = catalog
                .get(parent_def_id)
                .map_err(|e| err("invalid_def", e))?;
            let parent_nodes = def_nodes(parent_def);
            let pnode = parent_nodes
                .iter()
                .find(|n| n.id == node_id)
                .ok_or_else(|| err("node_not_found", format!("node '{node_id}' not found on uid {uid}")))?;
            if node_occupied(&parts, uid, &node_id, None) {
                return Err(err("node_occupied", format!("node '{node_id}' on uid {uid} is already occupied")));
            }
            let child_nodes = def_nodes(&def);
            let cnode = choose_child_node(&pnode, &child_nodes, None)
                .ok_or_else(|| err("incompatible_interface", format!("def '{}' has no node compatible with uid {uid} node '{node_id}'", def.id)))?;
            let parent_pos = part_vec3(parent, "pos")?;
            let child_pos = parent_pos + quat_rotate(&part_quat(parent, "rot")?, pnode.position_m)
                - quat_rotate(&Quat::IDENTITY, cnode.position_m);
            if !child_pos.is_finite() {
                return Err(err("invalid_value", "computed part position is not finite"));
            }
            new_part["parent"] = json!(uid);
            new_part["parent_node"] = json!(node_id);
            new_part["attach_node"] = json!(cnode.id);
            new_part["pos"] = json!(child_pos.to_array());
        } else {
            let as_root = req.get("as_root").and_then(|v| v.as_bool()).unwrap_or(false);
            let replace_root = req
                .get("replace_root")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            if !parts.is_empty() {
                if as_root && replace_root {
                    parts.clear();
                    candidate["stage_plan"] = json!([]);
                    candidate["stages"] = json!([]);
                    new_uid = 0;
                    new_part["uid"] = json!(new_uid);
                } else if as_root {
                    return Err(err(
                        "root_exists",
                        "craft already has parts; as_root requires replace_root=true to replace the existing craft",
                    ));
                } else {
                    return Err(err("root_exists", "craft already has a root part"));
                }
            }
        }
        parts.push(new_part);
        candidate["parts"] = Value::Array(parts);
        self.commit(candidate, "validation_error")
    }

    fn op_move_part(&mut self, req: &Value) -> Result<Value, ApiError> {
        let craft = self.require_craft()?.clone();
        let catalog = PartCatalog::builtin();
        let uid = req_u64(req, "uid")?;
        let attach = req
            .get("attach_to")
            .ok_or_else(|| err("invalid_request", "move_part requires 'attach_to'"))?;
        let target_uid = req_u64(attach, "uid")?;
        let target_node = req_str(attach, "node")?;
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
        if parts[idx].get("parent").map(|v| v.is_null()).unwrap_or(true) {
            return Err(err("cannot_move_root", "root part cannot be moved"));
        }
        if target_uid == uid || is_descendant(&parts, target_uid, uid) {
            return Err(err("cycle", "cannot attach a part to itself or its own subtree"));
        }
        let target = find_part(&parts, target_uid)
            .ok_or_else(|| err("not_found", format!("target parent uid {target_uid} not found")))?
            .clone();
        let target_def_id = target.get("def").and_then(|v| v.as_str()).unwrap_or("");
        let target_def = catalog
            .get(target_def_id)
            .map_err(|e| err("invalid_def", e))?;
        let target_nodes = def_nodes(target_def);
        let pnode = target_nodes
            .iter()
            .find(|n| n.id == target_node)
            .ok_or_else(|| err("node_not_found", format!("node '{target_node}' not found on uid {target_uid}")))?;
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
        let child_nodes = def_nodes(child_def);
        let existing_self = parts[idx]
            .get("attach_node")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let cnode = choose_child_node(&pnode, &child_nodes, existing_self.as_deref())
            .ok_or_else(|| err("incompatible_interface", format!("def '{child_def_id}' has no node compatible with uid {target_uid} node '{target_node}'")))?;
        let target_pos = part_vec3(&target, "pos")?;
        let target_rot = part_quat(&target, "rot")?;
        let old_pos = part_vec3(&parts[idx], "pos")?;
        let child_rot = part_quat(&parts[idx], "rot")?;
        let new_pos = target_pos + quat_rotate(&target_rot, pnode.position_m)
            - quat_rotate(&child_rot, cnode.position_m);
        let delta = new_pos - old_pos;
        // Move the whole subtree rigidly.
        let mut moving = vec![uid];
        let mut cursor = 0usize;
        while cursor < moving.len() {
            let cur = moving[cursor];
            for p in &parts {
                if p.get("parent").and_then(|v| v.as_u64()) == Some(cur) {
                    if let Some(cu) = p.get("uid").and_then(|v| v.as_u64()) {
                        if !moving.contains(&cu) {
                            moving.push(cu);
                        }
                    }
                }
            }
            cursor += 1;
        }
        for p in parts.iter_mut() {
            if let Some(pu) = p.get("uid").and_then(|v| v.as_u64()) {
                if moving.contains(&pu) {
                    let pos = part_vec3(p, "pos")? + delta;
                    p["pos"] = json!(pos.to_array());
                }
            }
        }
        parts[idx]["parent"] = json!(target_uid);
        parts[idx]["parent_node"] = json!(target_node);
        parts[idx]["attach_node"] = json!(cnode.id);
        candidate["parts"] = Value::Array(parts);
        self.commit(candidate, "validation_error")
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
        let idx = parts
            .iter()
            .position(|p| p.get("uid").and_then(|u| u.as_u64()) == Some(uid))
            .ok_or_else(|| err("not_found", format!("part uid {uid} not found")))?;
        if parts[idx].get("parent").map(|v| v.is_null()).unwrap_or(true) {
            return Err(err("cannot_remove_root", "root part cannot be removed"));
        }
        let mut remove_set = vec![uid];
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
        if remove_set.len() > 1 && !cascade {
            return Err(err(
                "has_children",
                format!("part uid {uid} has child parts; pass cascade=true to remove the subtree"),
            ));
        }
        parts.retain(|p| {
            p.get("uid")
                .and_then(|v| v.as_u64())
                .map(|u| !remove_set.contains(&u))
                .unwrap_or(true)
        });
        candidate["parts"] = Value::Array(parts);
        // Keep legacy stage grouping consistent and prune dangling stage-plan references.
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
        let def_id = part.get("def").and_then(|v| v.as_str()).unwrap_or("");
        let def = catalog.get(def_id).map_err(|e| err("invalid_def", e))?;
        validate_property(def, &key, value)?;
        part[&key] = value.clone();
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

fn def_nodes(def: &PartDef) -> Vec<AttachmentNodeDef> {
    if def.attachment_nodes.is_empty() {
        def.default_attachment_nodes()
    } else {
        def.attachment_nodes.clone()
    }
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

fn quat_rotate(q: &Quat, v: crate::math::Vec3) -> crate::math::Vec3 {
    q.rotate_vec(v)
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
    let parts = craft
        .get("parts")
        .and_then(|v| v.as_array())
        .ok_or_else(|| err("invalid_craft", "craft.parts must be an array"))?;
    if parts.is_empty() {
        return Err(err("invalid_craft", "craft.parts must be non-empty"));
    }
    let mut normalized: Vec<Value> = Vec::with_capacity(parts.len());
    let mut seen: std::collections::BTreeSet<u64> = std::collections::BTreeSet::new();
    for (i, p) in parts.iter().enumerate() {
        let mut p = p.clone();
        let uid = p.get("uid").and_then(|v| v.as_u64()).unwrap_or(i as u64);
        if !seen.insert(uid) {
            return Err(err("invalid_craft", format!("duplicate part uid {uid}")));
        }
        p["uid"] = json!(uid);
        if let Some(arr) = p.get("pos").and_then(|v| v.as_array()) {
            let v = crate::math::Vec3::new(
                arr.first().and_then(|x| x.as_f64()).unwrap_or(0.0),
                arr.get(1).and_then(|x| x.as_f64()).unwrap_or(0.0),
                arr.get(2).and_then(|x| x.as_f64()).unwrap_or(0.0),
            );
            if !v.is_finite() {
                return Err(err("invalid_craft", format!("part uid {uid} has non-finite pos")));
            }
        } else {
            return Err(err("invalid_craft", format!("part uid {uid} pos must be [x,y,z]")));
        }
        normalized.push(p);
    }
    normalized.sort_by_key(|p| p.get("uid").and_then(|v| v.as_u64()).unwrap_or(0));
    // Normalize fill and validate parent uids.
    for p in &mut normalized {
        if p.get("fill").and_then(|v| v.as_f64()).is_none() {
            p["fill"] = json!(1.0);
        }
    }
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
    // Infer missing attachment node ids from positions; explicit valid nodes are kept.
    let catalog = PartCatalog::builtin();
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
        let pdef_id = normalized[pi].get("def").and_then(|v| v.as_str()).unwrap_or("");
        let cdef_id = normalized[i].get("def").and_then(|v| v.as_str()).unwrap_or("");
        let pdef = catalog
            .get(pdef_id)
            .map_err(|e| err("invalid_def", e))?
            .clone();
        let cdef = catalog
            .get(cdef_id)
            .map_err(|e| err("invalid_def", e))?
            .clone();
        let pnodes = def_nodes(&pdef);
        let cnodes = def_nodes(&cdef);
        let existing_pn = normalized[i]
            .get("parent_node")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let existing_cn = normalized[i]
            .get("attach_node")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let (pn, cn) = infer_node_pair(
            &pnodes,
            &cnodes,
            part_vec3(&normalized[pi], "pos").map_err(|e| err("invalid_craft", e.message))?,
            part_vec3(&normalized[i], "pos").map_err(|e| err("invalid_craft", e.message))?,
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
    // 2. Directional fallback for imported layouts: child below parent (+Z) -> bottom/top.
    let dz = child_pos.z - parent_pos.z;
    let prefer_parent = if dz >= 0.0 { "bottom" } else { "top" };
    let prefer_child = if dz >= 0.0 { "top" } else { "bottom" };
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
    let mut uid_to_index: std::collections::BTreeMap<u64, usize> = std::collections::BTreeMap::new();
    for (i, p) in parts.iter().enumerate() {
        let uid = p
            .get("uid")
            .and_then(|v| v.as_u64())
            .ok_or_else(|| format!("craft.parts[{i}].uid missing"))?;
        uid_to_index.insert(uid, i);
    }
    // Mass / COM / bounds / contact radius from the native catalog definitions and part fills.
    let mut total_mass = 0.0_f64;
    let mut weighted_com = crate::math::Vec3::ZERO;
    let mut bounds_min = crate::math::Vec3::new(f64::INFINITY, f64::INFINITY, f64::INFINITY);
    let mut bounds_max = crate::math::Vec3::new(f64::NEG_INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    let mut rotated_corners: Vec<crate::math::Vec3> = Vec::new();
    for (i, p) in parts.iter().enumerate() {
        let def_id = p
            .get("def")
            .and_then(|v| v.as_str())
            .ok_or_else(|| format!("craft.parts[{i}].def missing"))?;
        let def = catalog.get(def_id)?;
        let fill = p.get("fill").and_then(|v| v.as_f64()).unwrap_or(1.0);
        if !(0.0..=1.0).contains(&fill) || !fill.is_finite() {
            return Err(format!("craft.parts[{i}].fill must be in [0,1]"));
        }
        let pos = part_vec3(p, "pos").map_err(|e| e.message)?;
        let rot = part_quat(p, "rot").map_err(|e| e.message)?;
        let mut part_mass = def.dry_mass;
        for rd in def.resources.values() {
            part_mass += rd.capacity * rd.fill * fill * rd.density;
        }
        total_mass += part_mass;
        weighted_com += pos * part_mass;
        let hx = def.size.x * 0.5;
        let hy = def.size.y * 0.5;
        let hz = def.size.z * 0.5;
        for sx in [-1.0, 1.0] {
            for sy in [-1.0, 1.0] {
                for sz in [-1.0, 1.0] {
                    let corner = pos + rot.rotate_vec(crate::math::Vec3::new(sx * hx, sy * hy, sz * hz));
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
                }
            }
        }
    }
    let com = if total_mass > 0.0 {
        weighted_com / total_mass
    } else {
        crate::math::Vec3::ZERO
    };
    let mut contact_radius = 0.0_f64;
    for c in &rotated_corners {
        contact_radius = contact_radius.max(c.z - com.z);
    }
    contact_radius = contact_radius.max(0.0);
    craft["com"] = json!([fmt_num(com.x), fmt_num(com.y), fmt_num(com.z)]);
    craft["bounds_min"] = json!([fmt_num(bounds_min.x), fmt_num(bounds_min.y), fmt_num(bounds_min.z)]);
    craft["bounds_max"] = json!([fmt_num(bounds_max.x), fmt_num(bounds_max.y), fmt_num(bounds_max.z)]);
    craft["contact_radius_m"] = json!(fmt_num(contact_radius));
    craft["entity_id"] = json!(1);
    craft["connections"] = build_connections(&craft["parts"]);
    // Build scenario part placements (parent index in sorted parts array; stable uid metadata).
    let mut placements = Vec::with_capacity(parts.len());
    for (i, p) in parts.iter().enumerate() {
        let uid = p.get("uid").and_then(|v| v.as_u64()).unwrap_or(i as u64);
        let pos = part_vec3(p, "pos").map_err(|e| e.message)?;
        let fill = p.get("fill").and_then(|v| v.as_f64()).unwrap_or(1.0);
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
        let mut pl = json!({
            "def": p.get("def").cloned().unwrap_or(Value::Null),
            "pos": {"x": pos.x, "y": pos.y, "z": pos.z},
            "fill": fill,
            "parent": parent_idx,
            "uid": uid,
        });
        if let Some(pn) = p.get("parent_node").and_then(|v| v.as_str()) {
            pl["parent_node"] = json!(pn);
        }
        if let Some(cn) = p.get("attach_node").and_then(|v| v.as_str()) {
            pl["attach_node"] = json!(cn);
        }
        placements.push(pl);
    }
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
    if let Some(plan) = craft.get("stage_plan") {
        if plan.is_null() {
            entity.as_object_mut().map(|o| o.remove("stage_plan"));
        } else {
            entity["stage_plan"] = plan.clone();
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
    // Lightweight additional core checks (non-fatal).
    let engine_count = analysis.get("engine_count").and_then(|v| v.as_u64()).unwrap_or(0);
    if engine_count == 0 {
        warnings.push("no_engine: craft has no engine part".to_string());
    }
    let has_command = parts.iter().any(|p| p.get("role").and_then(|v| v.as_str()) == Some("command"));
    if !has_command {
        warnings.push("no_command_part: craft has no command pod".to_string());
    }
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