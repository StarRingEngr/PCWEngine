//! Versioned protocol envelope, engine session adapter, permissions and compatibility policy.
//!
//! Wire format (JSON, one message per line):
//! Request  : {"protocol":"pcw/1","id":1,"source":"ai:agent","payload":{"op":"command","command":{...}}}
//! Response : {"protocol":"pcw/1","id":1,"ok":true,"result":{...}}
//! Error    : {"protocol":"pcw/1","id":1,"ok":false,"error":{"code":"...","message":"...","hint":"..."}}
//! Event    : {"notification":"event","protocol":"pcw/1","event":{...}}

use pcw_core::command::{Command, Query};
use pcw_core::event::SimEvent;
use pcw_core::scenario::Scenario;
use pcw_core::simulation::Simulation;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

pub const PROTOCOL_NAME: &str = "pcw/1";
pub const PROTOCOL_VERSION: u32 = 1;
pub const MIN_SUPPORTED_VERSION: u32 = 1;
pub const MAX_BATCH_DEPTH: u32 = 4;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Request {
    pub protocol: String,
    #[serde(default)]
    pub id: u64,
    #[serde(default)]
    pub source: String,
    pub payload: RequestPayload,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum RequestPayload {
    Hello {
        #[serde(default)]
        protocol_version: Option<u32>,
        #[serde(default)]
        client: Option<String>,
    },
    Command {
        command: Command,
    },
    Query {
        query: Query,
    },
    Batch {
        ops: Vec<RequestPayload>,
    },
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ProtocolError {
    pub code: String,
    pub message: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hint: Option<String>,
}

impl ProtocolError {
    pub fn new(code: &str, message: impl Into<String>, hint: Option<&str>) -> Self {
        Self {
            code: code.to_string(),
            message: message.into(),
            hint: hint.map(|h| h.to_string()),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Response {
    pub protocol: String,
    pub id: u64,
    pub ok: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<ProtocolError>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Notification {
    pub notification: String,
    pub protocol: String,
    pub event: SimEvent,
}

fn no_scenario_error() -> ProtocolError {
    ProtocolError::new(
        "no_scenario_loaded",
        "no scenario is loaded in this engine session",
        Some("start the headless server with an initial scenario (pcw-headless serve --scenario <file>); the first scenario is human-provided, later ones require the 'config' permission"),
    )
}

pub fn map_core_error(e: String) -> ProtocolError {
    if let Some(rest) = e.strip_prefix("PermissionDenied:") {
        return ProtocolError::new(
            "permission_denied",
            rest.trim().to_string(),
            Some("AI default permissions are read_only + control; state_modify / config must be granted explicitly by a human source"),
        );
    }
    let lower = e.to_lowercase();
    if lower.contains("does not exist")
        || lower.contains("not a vessel")
        || lower.contains("unknown")
        || lower.contains("invalid")
        || lower.contains("must be")
        || lower.contains("out of range")
        || lower.contains("only allowed")
        || lower.contains("cannot ")
        || lower.contains("no active")
        || lower.contains("already active")
        || lower.contains("not enabled")
    {
        return ProtocolError::new("invalid_argument", e, None);
    }
    if lower.contains("parse") {
        return ProtocolError::new("bad_request", e, None);
    }
    ProtocolError::new("execution_failed", e, None)
}

/// Stateful engine session: one Simulation + protocol delivery cursor.
pub struct EngineSession {
    pub sim: Option<Simulation>,
    last_delivered_event_id: u64,
}

impl EngineSession {
    pub fn empty() -> Self {
        Self {
            sim: None,
            last_delivered_event_id: 0,
        }
    }

    pub fn from_scenario(scenario: &Scenario) -> Result<Self, String> {
        let sim = Simulation::new(scenario)?;
        Ok(Self {
            sim: Some(sim),
            last_delivered_event_id: 0,
        })
    }

    pub fn from_scenario_json(text: &str) -> Result<Self, String> {
        let sim = Simulation::from_json(text)?;
        Ok(Self {
            sim: Some(sim),
            last_delivered_event_id: 0,
        })
    }

    pub fn from_scenario_file(path: &str) -> Result<Self, String> {
        let text = std::fs::read_to_string(path).map_err(|e| format!("read '{path}': {e}"))?;
        Self::from_scenario_json(&text)
    }

    fn collect_new_events(&mut self) -> Vec<SimEvent> {
        let mut out = Vec::new();
        if let Some(sim) = &self.sim {
            for ev in &sim.world.events.events {
                if ev.id > self.last_delivered_event_id {
                    out.push(ev.clone());
                    self.last_delivered_event_id = ev.id;
                }
            }
            // If the event log ring buffer dropped old events, jump the cursor to the oldest retained.
            if let Some(first) = sim.world.events.events.first() {
                if self.last_delivered_event_id + 1 < first.id {
                    self.last_delivered_event_id = first.id;
                }
            }
            if let Some(last) = sim.world.events.events.last() {
                if last.id > self.last_delivered_event_id {
                    self.last_delivered_event_id = last.id;
                }
            }
        }
        out
    }

    fn hello(&self, protocol_version: Option<u32>, client: Option<String>) -> Result<Value, ProtocolError> {
        if let Some(v) = protocol_version {
            if v != PROTOCOL_VERSION {
                return Err(ProtocolError::new(
                    "incompatible_protocol_version",
                    format!("client requested protocol_version {v}, server speaks {PROTOCOL_VERSION}"),
                    Some("supported versions: [1] (protocol 'pcw/1'); upgrade the client or server"),
                ));
            }
        }
        let permissions = self
            .sim
            .as_ref()
            .map(|s| s.permissions.names())
            .unwrap_or_else(|| vec!["read_only".to_string(), "control".to_string()]);
        let scenario = self
            .sim
            .as_ref()
            .map(|s| s.scenario.name.clone());
        Ok(json!({
            "server": "PCWEngine",
            "core_version": pcw_core::CORE_VERSION,
            "protocol": PROTOCOL_NAME,
            "protocol_version": PROTOCOL_VERSION,
            "min_supported_version": MIN_SUPPORTED_VERSION,
            "supported_versions": [PROTOCOL_VERSION],
            "client": client,
            "scenario_loaded": self.sim.is_some(),
            "scenario": scenario,
            "permissions": permissions,
            "compatibility_policy": {
                "versioning": "major protocol name is pinned ('pcw/1'); incompatible versions are rejected with incompatible_protocol_version",
                "backward_compatible_changes": "additive optional fields in requests are ignored; new response fields may be added; new error codes may appear",
                "unknown_operations": "rejected with structured error 'unsupported_operation'; server keeps running",
                "deprecation": "documented in 06_AIAgent_Protocol.md before removal in a new major version",
            },
            "capabilities": [
                "command:step", "command:pause", "command:resume", "command:set_time_scale",
                "command:load_scenario", "command:send_input", "command:set_state", "command:configure",
                "command:record_start", "command:record_stop", "command:replay",
                "command:grant_permission", "command:schedule_event",
                "command:activate_next_stage", "command:set_attitude_target",
                "query:stage_plan",
                "query:state", "query:derived", "query:events", "query:causal_chain", "query:snapshot",
                "query:history", "query:telemetry", "query:audit", "query:permissions",
                "query:capabilities", "query:recording", "query:models", "query:part_catalog",
                "query:craft_analysis",
                "ground:rigid_body", "derived:gimbal_geometry",
                "data:attachment_nodes", "data:craft_connections",
                "service:craft-serve",
                "coords:craft_local_v4", "parts:mvp_v4", "damage:hp_explosion",
                "query:trajectory", "craft-serve:catalog/new/set_geometry",
                "parts:multi_assembly_v5", "craft-serve:detach_part/auto_resize",
                "data:node_occupancy", "data:launch_site", "data:controls_throttle",
                "structure:damage_v7", "structure:breakup_plan_a", "physics:free_assembly_6dof",
                "events:AssemblyCollision", "derived:assemblies_v7", "derived:connections_v7",
                "batch"
            ],
        }))
    }

    fn dispatch(
        &mut self,
        source: &str,
        payload: RequestPayload,
        depth: u32,
    ) -> (Result<Value, ProtocolError>, Vec<SimEvent>) {
        match payload {
            RequestPayload::Hello {
                protocol_version,
                client,
            } => (self.hello(protocol_version, client), Vec::new()),
            RequestPayload::Command { command } => {
                let res = match self.sim.as_mut() {
                    Some(sim) => sim.execute(source, command).map_err(map_core_error),
                    None => Err(no_scenario_error()),
                };
                let events = self.collect_new_events();
                (res, events)
            }
            RequestPayload::Query { query } => {
                let res = match self.sim.as_mut() {
                    Some(sim) => sim.query(source, query).map_err(map_core_error),
                    None => Err(no_scenario_error()),
                };
                (res, Vec::new())
            }
            RequestPayload::Batch { ops } => {
                if depth >= MAX_BATCH_DEPTH {
                    return (
                        Err(ProtocolError::new(
                            "invalid_argument",
                            "batch nesting depth exceeded",
                            Some("maximum batch nesting depth is 4"),
                        )),
                        Vec::new(),
                    );
                }
                let mut results = Vec::with_capacity(ops.len());
                let mut events = Vec::new();
                for op in ops {
                    let (r, e) = self.dispatch(source, op, depth + 1);
                    events.extend(e);
                    match r {
                        Ok(v) => results.push(json!({"ok": true, "result": v})),
                        Err(er) => results.push(json!({"ok": false, "error": er})),
                    }
                }
                (Ok(json!({"results": results})), events)
            }
        }
    }

    pub fn handle_payload(
        &mut self,
        source: &str,
        payload: RequestPayload,
    ) -> (Response, Vec<SimEvent>) {
        let (res, events) = self.dispatch(source, payload, 0);
        let resp = match res {
            Ok(v) => Response {
                protocol: PROTOCOL_NAME.to_string(),
                id: 0,
                ok: true,
                result: Some(v),
                error: None,
            },
            Err(e) => Response {
                protocol: PROTOCOL_NAME.to_string(),
                id: 0,
                ok: false,
                result: None,
                error: Some(e),
            },
        };
        (resp, events)
    }

    /// Process one JSON line; returns serialized response followed by event notifications.
    pub fn handle_line(&mut self, line: &str) -> Vec<String> {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            return Vec::new();
        }
        let val: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(e) => {
                return vec![error_line(
                    0,
                    "bad_request",
                    format!("invalid JSON: {e}"),
                    Some("send one JSON object per line, see 06_AIAgent_Protocol.md"),
                )]
            }
        };
        let id = val.get("id").and_then(|x| x.as_u64()).unwrap_or(0);
        let protocol = val
            .get("protocol")
            .and_then(|x| x.as_str())
            .unwrap_or("")
            .to_string();
        if protocol != PROTOCOL_NAME {
            return vec![error_line(
                id,
                "incompatible_protocol_version",
                format!("unsupported or missing protocol '{protocol}'"),
                Some("this server speaks 'pcw/1' (protocol_version 1); see 06_AIAgent_Protocol.md"),
            )];
        }
        let source = val
            .get("source")
            .and_then(|x| x.as_str())
            .filter(|s| !s.trim().is_empty())
            .unwrap_or("ai:unknown")
            .to_string();
        let payload_val = val.get("payload").cloned().unwrap_or(Value::Null);
        let payload: RequestPayload = match serde_json::from_value(payload_val) {
            Ok(p) => p,
            Err(e) => {
                let msg = e.to_string();
                let (code, hint) = if msg.contains("unknown variant") {
                    (
                        "unsupported_operation",
                        Some("supported ops: hello, command, query, batch; unknown variants are rejected without touching engine state"),
                    )
                } else {
                    (
                        "bad_request",
                        Some("payload must be an object with 'op' and its parameters; see 06_AIAgent_Protocol.md"),
                    )
                };
                return vec![error_line(id, code, format!("invalid payload: {msg}"), hint)];
            }
        };
        let (mut resp, events) = self.handle_payload(&source, payload);
        resp.id = id;
        let mut out = Vec::with_capacity(1 + events.len());
        out.push(serde_json::to_string(&resp).unwrap_or_else(|_| {
            error_line(id, "serialization_error", "failed to serialize response".to_string(), None)
        }));
        for ev in events {
            let n = Notification {
                notification: "event".to_string(),
                protocol: PROTOCOL_NAME.to_string(),
                event: ev,
            };
            if let Ok(s) = serde_json::to_string(&n) {
                out.push(s);
            }
        }
        out
    }
}

pub fn error_line(id: u64, code: &str, message: String, hint: Option<&str>) -> String {
    let resp = Response {
        protocol: PROTOCOL_NAME.to_string(),
        id,
        ok: false,
        result: None,
        error: Some(ProtocolError::new(code, message, hint)),
    };
    serde_json::to_string(&resp).unwrap_or_else(|_| {
        format!("{{\"protocol\":\"{PROTOCOL_NAME}\",\"id\":{id},\"ok\":false,\"error\":{{\"code\":\"internal_error\",\"message\":\"serialization failure\"}}}}")
    })
}