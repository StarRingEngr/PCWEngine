//! Integration tests for pcw-protocol: envelope/version negotiation, permissions, batch,
//! notifications, recording/replay and the C ABI.

use pcw_core::command::{Command, Query};
use pcw_protocol::cabi::*;
use pcw_protocol::protocol::*;
use pcw_verify::scenarios::{rocket_burn_scenario, sample_scenarios};
use serde_json::{json, Value};
use std::ffi::{c_char, CString};

fn scenario_json() -> String {
    let sc = rocket_burn_scenario();
    serde_json::to_string(&sc).unwrap()
}

fn session() -> EngineSession {
    EngineSession::from_scenario_json(&scenario_json()).expect("scenario loads")
}

fn req(id: u64, source: &str, payload: Value) -> String {
    json!({"protocol": "pcw/1", "id": id, "source": source, "payload": payload}).to_string()
}

fn parse_responses(lines: &[String]) -> (Value, Vec<Value>) {
    assert!(!lines.is_empty(), "expected at least one response line");
    let resp: Value = serde_json::from_str(&lines[0]).expect("response is JSON");
    let notes: Vec<Value> = lines[1..]
        .iter()
        .map(|l| serde_json::from_str(l).expect("notification is JSON"))
        .collect();
    (resp, notes)
}

#[test]
fn hello_and_version_negotiation() {
    let mut s = session();
    let lines = s.handle_line(&req(1, "ai:agent", json!({"op": "hello", "protocol_version": 1, "client": "test"})));
    let (resp, notes) = parse_responses(&lines);
    assert!(notes.is_empty());
    assert_eq!(resp["ok"], true);
    assert_eq!(resp["id"], 1);
    assert_eq!(resp["result"]["protocol"], "pcw/1");
    assert_eq!(resp["result"]["protocol_version"], 1);
    assert_eq!(resp["result"]["scenario_loaded"], true);
    assert_eq!(resp["result"]["min_supported_version"], 1);
    let perms = resp["result"]["permissions"].as_array().unwrap();
    assert!(perms.iter().any(|p| p == "read_only") && perms.iter().any(|p| p == "control"));
    assert!(!perms.iter().any(|p| p == "state_modify"));
    assert!(!perms.iter().any(|p| p == "config"));
    assert!(resp["result"]["capabilities"].as_array().unwrap().len() >= 10);

    // Unsupported protocol_version in hello.
    let lines = s.handle_line(&req(2, "ai:agent", json!({"op": "hello", "protocol_version": 2})));
    let (resp, _) = parse_responses(&lines);
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "incompatible_protocol_version");
    assert!(resp["error"]["hint"].as_str().unwrap().contains("1"));

    // Wrong protocol name in envelope -> rejected, id preserved.
    let bad = json!({"protocol": "pcw/0", "id": 9, "source": "ai:agent", "payload": {"op": "hello"}}).to_string();
    let (resp, _) = parse_responses(&s.handle_line(&bad));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["id"], 9);
    assert_eq!(resp["error"]["code"], "incompatible_protocol_version");

    // Empty session: hello works, data ops return no_scenario_loaded.
    let mut empty = EngineSession::empty();
    let (resp, _) = parse_responses(&empty.handle_line(&req(3, "ai:agent", json!({"op": "hello"}))));
    assert_eq!(resp["ok"], true);
    assert_eq!(resp["result"]["scenario_loaded"], false);
    let (resp, _) = parse_responses(&empty.handle_line(&req(4, "ai:agent", json!({"op": "query", "query": {"query": "telemetry"}}))));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "no_scenario_loaded");
}

#[test]
fn permissions_default_deny_and_human_grants() {
    let mut s = session();
    // StateModify denied for AI by default.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        1,
        "ai:agent",
        json!({"op": "command", "command": {"command": "set_state", "entity": 1, "mass": 999.0}}),
    )));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "permission_denied");

    // AI cannot grant itself permissions.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        2,
        "ai:agent",
        json!({"op": "command", "command": {"command": "grant_permission", "permission": "state_modify", "grant": true}}),
    )));
    assert_eq!(resp["ok"], false);

    // Config denied at tick 0 for AI.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        3,
        "ai:agent",
        json!({"op": "command", "command": {"command": "configure", "dt_core": 0.02}}),
    )));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "permission_denied");

    // Human grants StateModify.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        4,
        "human:operator",
        json!({"op": "command", "command": {"command": "grant_permission", "permission": "state_modify", "grant": true, "reason": "test"}}),
    )));
    assert_eq!(resp["ok"], true);

    // Now SetState succeeds and is audited.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        5,
        "ai:agent",
        json!({"op": "command", "command": {"command": "set_state", "entity": 1, "mass": 999.0}}),
    )));
    assert_eq!(resp["ok"], true);
    let state = s.sim.as_ref().unwrap().world.state.get(1).unwrap();
    assert!((state.body.mass - 999.0).abs() < 1e-9);

    // Human grants Config, then Configure works at tick 0 and fails after stepping.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        6,
        "human:operator",
        json!({"op": "command", "command": {"command": "grant_permission", "permission": "config", "grant": true}}),
    )));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(
        7,
        "ai:agent",
        json!({"op": "command", "command": {"command": "configure", "dt_core": 0.02}}),
    )));
    assert_eq!(resp["ok"], true, "configure at tick 0 after config grant: {resp}");
    let (resp, _) = parse_responses(&s.handle_line(&req(8, "ai:agent", json!({"op": "command", "command": {"command": "step", "ticks": 1}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(
        9,
        "ai:agent",
        json!({"op": "command", "command": {"command": "configure", "dt_core": 0.03}}),
    )));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "invalid_argument");

    // Audit log contains denied and allowed entries.
    let (resp, _) = parse_responses(&s.handle_line(&req(10, "ai:agent", json!({"op": "query", "query": {"query": "audit", "limit": 100}}))));
    assert_eq!(resp["ok"], true);
    let audit = resp["result"]["entries"].as_array().unwrap();
    assert!(audit.iter().any(|e| e["allowed"] == false && e["permission"] == "state_modify"));
    assert!(audit.iter().any(|e| e["allowed"] == true && e["source"] == "human:operator"));
    assert!(audit.iter().any(|e| e["allowed"] == true && e["action"] == "set_state"));
}

#[test]
fn batch_unknown_ops_and_malformed_input() {
    let mut s = session();
    let batch = json!({"op": "batch", "ops": [
        {"op": "hello", "protocol_version": 1},
        {"op": "query", "query": {"query": "telemetry"}},
        {"op": "query", "query": {"query": "derived", "entity": 1}},
        {"op": "command", "command": {"command": "set_state", "entity": 1, "mass": 1.0}},
    ]});
    let (resp, _) = parse_responses(&s.handle_line(&req(11, "ai:agent", batch)));
    assert_eq!(resp["ok"], true);
    let results = resp["result"]["results"].as_array().unwrap();
    assert_eq!(results.len(), 4);
    assert_eq!(results[0]["ok"], true);
    assert_eq!(results[1]["ok"], true);
    assert_eq!(results[2]["ok"], true);
    assert_eq!(results[3]["ok"], false);
    assert_eq!(results[3]["error"]["code"], "permission_denied");

    // Unknown operation: structured error, id preserved, engine state untouched.
    let (resp, _) = parse_responses(&s.handle_line(&req(12, "ai:agent", json!({"op": "self_destruct"}))));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["id"], 12);
    assert_eq!(resp["error"]["code"], "unsupported_operation");
    assert!(resp["error"]["hint"].as_str().unwrap().contains("hello"));
    assert_eq!(s.sim.as_ref().unwrap().world.tick, 0);

    // Unknown command variant.
    let (resp, _) = parse_responses(&s.handle_line(&req(
        13,
        "ai:agent",
        json!({"op": "command", "command": {"command": "teleport"}}),
    )));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["id"], 13);
    assert!(resp["error"]["code"] == "unsupported_operation" || resp["error"]["code"] == "bad_request");

    // Malformed JSON.
    let (resp, _) = parse_responses(&s.handle_line("{not json"));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["id"], 0);
    assert_eq!(resp["error"]["code"], "bad_request");

    // Batch nesting depth limit.
    let mut nested = json!({"op": "query", "query": {"query": "telemetry"}});
    for _ in 0..(MAX_BATCH_DEPTH + 1) {
        nested = json!({"op": "batch", "ops": [nested]});
    }
    let (resp, _) = parse_responses(&s.handle_line(&req(14, "ai:agent", nested)));
    assert_eq!(resp["ok"], true);
    let txt = resp.to_string();
    assert!(txt.contains("batch nesting depth exceeded"));
}

#[test]
fn command_query_and_event_notifications() {
    let mut s = session();
    // Step 30 ticks: engine throttle is commanded at tick 0 by the scenario.
    let (resp, notes) = parse_responses(&s.handle_line(&req(1, "ai:agent", json!({"op": "command", "command": {"command": "step", "ticks": 30}}))));
    assert_eq!(resp["ok"], true);
    assert_eq!(resp["result"]["tick"], 30);
    assert!(!notes.is_empty(), "stepping an engine burn must emit event notifications");
    for n in &notes {
        assert_eq!(n["notification"], "event");
        assert_eq!(n["protocol"], "pcw/1");
        assert!(n["event"]["kind"].is_string());
        assert!(n["event"]["id"].is_u64());
    }
    let total_events = notes.len();

    // Next raw line without events must not re-deliver old notifications.
    let (resp, notes2) = parse_responses(&s.handle_line(&req(2, "ai:agent", json!({"op": "query", "query": {"query": "telemetry"}}))));
    assert_eq!(resp["ok"], true);
    assert!(notes2.is_empty());
    assert_eq!(resp["result"]["tick"], 30);

    // Query events returns the same event set.
    let (resp, _) = parse_responses(&s.handle_line(&req(3, "ai:agent", json!({"op": "query", "query": {"query": "events"}}))));
    assert_eq!(resp["ok"], true);
    let ev_count = resp["result"]["events"].as_array().map(|a| a.len()).unwrap_or_else(|| resp["result"].as_array().map(|a| a.len()).unwrap_or(0));
    assert_eq!(ev_count, total_events);

    // Pause/resume toggle wall-clock pacing (explicit Step works while paused by design).
    let (resp, _) = parse_responses(&s.handle_line(&req(4, "ai:agent", json!({"op": "command", "command": {"command": "pause"}}))));
    assert_eq!(resp["ok"], true);
    assert_eq!(resp["result"]["paused"], true);
    assert!(s.sim.as_ref().unwrap().scheduler.paused);
    let (resp, _) = parse_responses(&s.handle_line(&req(5, "ai:agent", json!({"op": "command", "command": {"command": "step", "ticks": 5}}))));
    assert_eq!(resp["ok"], true);
    assert_eq!(resp["result"]["tick"], 35, "explicit Step is tick-budgeted and works while paused");
    let (resp, _) = parse_responses(&s.handle_line(&req(6, "ai:agent", json!({"op": "command", "command": {"command": "resume"}}))));
    assert_eq!(resp["ok"], true);
    assert!(!s.sim.as_ref().unwrap().scheduler.paused);

    // Recording must start at tick 0: use a fresh session for the recording/replay flow.
    let mut s = session();
    let (resp, _) = parse_responses(&s.handle_line(&req(7, "ai:agent", json!({"op": "command", "command": {"command": "record_start", "label": "proto", "checkpoint_interval": 10}}))));
    assert_eq!(resp["ok"], true, "record_start at tick 0: {resp}");
    let (resp, _) = parse_responses(&s.handle_line(&req(8, "ai:agent", json!({"op": "command", "command": {"command": "step", "ticks": 50}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(9, "ai:agent", json!({"op": "command", "command": {"command": "record_stop"}}))));
    assert_eq!(resp["ok"], true);
    let rec = s.sim.as_ref().unwrap().last_recording.clone().expect("recording stored");
    assert!(rec.checkpoints.len() >= 5);
    // A recording that has ended can only be started again at tick 0; here we just replay it.
    let (resp, _) = parse_responses(&s.handle_line(&req(10, "ai:agent", json!({"op": "command", "command": {"command": "replay", "recording": rec}}))));
    assert_eq!(resp["ok"], false, "replay requires state_modify");
    let (resp, _) = parse_responses(&s.handle_line(&req(11, "human:operator", json!({"op": "command", "command": {"command": "grant_permission", "permission": "state_modify", "grant": true}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(12, "ai:agent", json!({"op": "command", "command": {"command": "replay", "recording": rec}}))));
    assert_eq!(resp["ok"], true, "replay after grant: {resp}");
    assert_eq!(resp["result"]["ok"], true);
    assert_eq!(resp["result"]["mismatches"].as_array().map(|a| a.len()).unwrap_or(0), 0);
    assert!(resp["result"]["checkpoints_compared"].as_u64().unwrap() >= 5);

    // LoadScenario requires Config; after a human grants Config it succeeds (no recording active).
    let sc_val = serde_json::to_value(sample_scenarios()[0].clone()).unwrap();
    let (resp, _) = parse_responses(&s.handle_line(&req(13, "ai:agent", json!({"op": "command", "command": {"command": "load_scenario", "scenario": sc_val}}))));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "permission_denied");
    let (resp, _) = parse_responses(&s.handle_line(&req(14, "human:operator", json!({"op": "command", "command": {"command": "grant_permission", "permission": "config", "grant": true}}))));
    assert_eq!(resp["ok"], true);
    let sc_val = serde_json::to_value(sample_scenarios()[0].clone()).unwrap();
    let (resp, _) = parse_responses(&s.handle_line(&req(15, "ai:agent", json!({"op": "command", "command": {"command": "load_scenario", "scenario": sc_val}}))));
    assert_eq!(resp["ok"], true, "load_scenario after config grant: {resp}");
    assert_eq!(s.sim.as_ref().unwrap().world.tick, 0);
    assert!(s.sim.as_ref().unwrap().scenario.name.contains("orbit"));
}

#[test]
fn core_commands_are_serde_roundtrip_compatible() {
    // The protocol carries pcw-core Command/Query directly; ensure JSON shapes stay stable.
    let c = Command::SetTimeScale { scale: 2.0 };
    let v = serde_json::to_value(&c).unwrap();
    assert_eq!(v["command"], "set_time_scale");
    let q = Query::Telemetry;
    assert_eq!(serde_json::to_value(&q).unwrap()["query"], "telemetry");
    let _ = Command::Pause;
}

#[test]
fn c_abi_roundtrip() {
    assert_eq!(pcw_protocol_version(), 1);
    let name = unsafe { std::ffi::CStr::from_ptr(pcw_protocol_name()) };
    assert_eq!(name.to_str().unwrap(), "pcw/1");

    let sc = CString::new(scenario_json()).unwrap();
    let handle = pcw_create(sc.as_ptr());
    assert!(!handle.is_null());

    // hello
    let hello = CString::new(req(1, "ai:agent", json!({"op": "hello"}))).unwrap();
    let r_ptr = pcw_request(handle, hello.as_ptr());
    assert!(!r_ptr.is_null());
    let r_str = unsafe { std::ffi::CStr::from_ptr(r_ptr) }.to_str().unwrap().to_string();
    pcw_string_free(r_ptr);
    let r: Value = serde_json::from_str(&r_str).unwrap();
    assert_eq!(r["ok"], true);
    assert_eq!(r["result"]["protocol_version"], 1);

    // step 20 ticks -> events queued
    let step = CString::new(req(2, "ai:agent", json!({"op": "command", "command": {"command": "step", "ticks": 20}}))).unwrap();
    let r_ptr = pcw_request(handle, step.as_ptr());
    let r: Value = serde_json::from_str(unsafe { std::ffi::CStr::from_ptr(r_ptr) }.to_str().unwrap()).unwrap();
    pcw_string_free(r_ptr);
    assert_eq!(r["ok"], true);
    assert_eq!(r["result"]["tick"], 20);

    let ev_ptr = pcw_drain_events(handle);
    let ev: Value = serde_json::from_str(unsafe { std::ffi::CStr::from_ptr(ev_ptr) }.to_str().unwrap()).unwrap();
    pcw_string_free(ev_ptr);
    let arr = ev.as_array().unwrap();
    assert!(!arr.is_empty());
    assert_eq!(arr[0]["notification"], "event");

    // drained again -> empty array
    let ev_ptr = pcw_drain_events(handle);
    let ev2: Value = serde_json::from_str(unsafe { std::ffi::CStr::from_ptr(ev_ptr) }.to_str().unwrap()).unwrap();
    pcw_string_free(ev_ptr);
    assert_eq!(ev2.as_array().unwrap().len(), 0);

    // denied request sets last_error
    let deny = CString::new(req(3, "ai:agent", json!({"op": "command", "command": {"command": "set_state", "entity": 1, "mass": 1.0}}))).unwrap();
    let r_ptr = pcw_request(handle, deny.as_ptr());
    let r: Value = serde_json::from_str(unsafe { std::ffi::CStr::from_ptr(r_ptr) }.to_str().unwrap()).unwrap();
    pcw_string_free(r_ptr);
    assert_eq!(r["error"]["code"], "permission_denied");
    let e_ptr = pcw_last_error(handle);
    let e = unsafe { std::ffi::CStr::from_ptr(e_ptr) }.to_str().unwrap().to_string();
    pcw_string_free(e_ptr);
    assert!(!e.is_empty());

    // null handle safety
    let null_req: *const c_char = std::ptr::null();
    let r_ptr = pcw_request(std::ptr::null_mut(), null_req);
    let r: Value = serde_json::from_str(unsafe { std::ffi::CStr::from_ptr(r_ptr) }.to_str().unwrap()).unwrap();
    pcw_string_free(r_ptr);
    assert_eq!(r["error"]["code"], "invalid_handle");
    pcw_destroy(std::ptr::null_mut());

    pcw_destroy(handle);

    // invalid scenario JSON: handle still returned, operations fail cleanly, last_error explains.
    let bad = CString::new("{not a scenario").unwrap();
    let h2 = pcw_create(bad.as_ptr());
    assert!(!h2.is_null());
    let e_ptr = pcw_last_error(h2);
    let e = unsafe { std::ffi::CStr::from_ptr(e_ptr) }.to_str().unwrap().to_string();
    pcw_string_free(e_ptr);
    assert!(e.contains("failed to load scenario"));
    let h_ptr = CString::new(req(4, "ai:agent", json!({"op": "hello"}))).unwrap();
    let r_ptr = pcw_request(h2, h_ptr.as_ptr());
    let r: Value = serde_json::from_str(unsafe { std::ffi::CStr::from_ptr(r_ptr) }.to_str().unwrap()).unwrap();
    pcw_string_free(r_ptr);
    assert_eq!(r["ok"], true);
    assert_eq!(r["result"]["scenario_loaded"], false);
    pcw_destroy(h2);
}

#[test]
fn state_modify_through_direct_enum_api() {
    let mut s = session();
    let (resp, _) = s.handle_payload("human:operator", RequestPayload::Command { command: Command::GrantPermission { permission: pcw_core::command::Permission::StateModify, grant: true, reason: "api test".into() } });
    assert!(resp.ok, "{:?}", resp.error);
    let (resp, _) = s.handle_payload("ai:agent", RequestPayload::Command { command: Command::SetState { entity: 1, pos: None, vel: Some(pcw_core::math::Vec3::new(0.0, 100.0, 0.0)), mass: None, attitude: None, ang_vel: None } });
    assert!(resp.ok, "{:?}", resp.error);
    let (resp, _) = s.handle_payload("ai:agent", RequestPayload::Query { query: Query::Derived { entity: 1 } });
    assert!(resp.ok);
    let _ = resp.result.unwrap();
}

#[test]
fn part_catalog_and_propulsion_derived_readonly_fields() {
    // Read-only core extensions for the Python UI: built-in part catalog query and per-tick
    // propulsion diagnostics in Derived. Neither changes command semantics or physics.
    let scenario = include_str!("../../../scenarios/rocket_first_flight.json");
    let mut s = EngineSession::from_scenario_json(scenario).expect("first-flight scenario loads");

    let (resp, _) = parse_responses(&s.handle_line(&req(1, "human:pcw_ui", json!({"op": "hello", "protocol_version": 1, "client": "test"}))));
    assert_eq!(resp["ok"], true);
    assert!(resp["result"]["capabilities"]
        .as_array()
        .unwrap()
        .iter()
        .any(|c| c == "query:part_catalog"));

    let (resp, _) = parse_responses(&s.handle_line(&req(2, "human:pcw_ui", json!({"op": "query", "query": {"query": "part_catalog"}}))));
    assert_eq!(resp["ok"], true);
    let parts = resp["result"]["parts"].as_array().unwrap();
    assert!(parts.len() >= 3);
    let capsule = parts.iter().find(|p| p["id"] == "capsule_mk1").expect("capsule in catalog");
    assert_eq!(capsule["dry_mass"], 1500.0);
    assert_eq!(capsule["size"], json!({"x": 2.5, "y": 2.5, "z": 3.0}));
    assert!(capsule["resources"]["propellant"]["capacity"].as_f64().unwrap() > 0.0);
    let engine = parts.iter().find(|p| p["id"] == "engine_chem_m").expect("engine in catalog");
    assert_eq!(engine["engine"]["thrust_vac"], 60000.0);
    assert_eq!(engine["engine"]["isp_vac"], 345.0);
    assert_eq!(engine["engine"]["thrust_dir_body"], json!({"x": 0.0, "y": 0.0, "z": -1.0}));

    // Tick 0: engine off, wet mass = 1500 + 120 + 300 + 240 + 900 = 3060 kg.
    let (resp, _) = parse_responses(&s.handle_line(&req(3, "human:pcw_ui", json!({"op": "query", "query": {"query": "derived", "entity": 1}}))));
    assert_eq!(resp["ok"], true);
    let d0 = &resp["result"];
    assert_eq!(d0["mass_kg"], 3060.0);
    assert_eq!(d0["resources"]["propellant"]["amount"], 1140.0);
    assert_eq!(d0["engine_active"], false);
    assert_eq!(d0["thrust_n"], 0.0);
    assert_eq!(d0["mass_flow_kg_s"], 0.0);

    // Human pilot commands full throttle through the pcw/1 protocol.
    let (resp, _) = parse_responses(&s.handle_line(&req(4, "human:pcw_ui", json!({"op": "command", "command": {"command": "send_input", "entity": 1, "throttle": 1.0}}))));
    assert_eq!(resp["ok"], true, "{resp}");
    let (resp, _) = parse_responses(&s.handle_line(&req(5, "human:pcw_ui", json!({"op": "command", "command": {"command": "step", "ticks": 1}}))));
    assert_eq!(resp["ok"], true, "{resp}");
    let (resp, _) = parse_responses(&s.handle_line(&req(6, "human:pcw_ui", json!({"op": "query", "query": {"query": "derived", "entity": 1}}))));
    let d1 = &resp["result"];
    assert_eq!(d1["engine_active"], true);
    assert_eq!(d1["vertical_speed_m_s"].as_f64().unwrap(), d1["speed_m_s"].as_f64().unwrap());
    assert!(d1["vertical_speed_m_s"].as_f64().unwrap() > 0.0);
    assert!(d1["horizontal_speed_m_s"].as_f64().unwrap().abs() < 1e-9);
    assert!((d1["thrust_n"].as_f64().unwrap() - 60000.0).abs() < 1e-6);
    let expected_mdot = 60000.0 / (345.0 * 9.80665);
    assert!((d1["mass_flow_kg_s"].as_f64().unwrap() - expected_mdot).abs() < 1e-6);
    assert!(d1["mass_kg"].as_f64().unwrap() < 3060.0);
    assert!(d1["thrust_to_weight"].as_f64().unwrap() > 1.99);
    // Mass accounting: consumed propellant over one 0.05 s tick equals mdot * dt.
    let consumed = 3060.0 - d1["mass_kg"].as_f64().unwrap();
    assert!((consumed - expected_mdot * 0.05).abs() < 1e-6);

    // Throttle down: thrust/mass-flow drop to zero and the engine reports inactive.
    let (resp, _) = parse_responses(&s.handle_line(&req(7, "human:pcw_ui", json!({"op": "command", "command": {"command": "send_input", "entity": 1, "throttle": 0.0}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(8, "human:pcw_ui", json!({"op": "command", "command": {"command": "step", "ticks": 1}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(9, "human:pcw_ui", json!({"op": "query", "query": {"query": "derived", "entity": 1}}))));
    let d2 = &resp["result"];
    assert_eq!(d2["engine_active"], false);
    assert_eq!(d2["thrust_n"], 0.0);
    assert_eq!(d2["mass_flow_kg_s"], 0.0);
    assert_eq!(d2["thrust_to_weight"], 0.0);
}

#[test]
fn native_catalog_entries_and_craft_analysis() {
    let scenario = include_str!("../../../scenarios/rocket_first_flight.json");
    let mut s = EngineSession::from_scenario_json(scenario).expect("first-flight scenario loads");

    // hello advertises the new read-only query.
    let (resp, _) = parse_responses(&s.handle_line(&req(1, "human:pcw_ui", json!({"op": "hello"}))));
    assert!(resp["result"]["capabilities"]
        .as_array()
        .unwrap()
        .iter()
        .any(|c| c == "query:craft_analysis"));

    // Five new native PartDefs are published by part_catalog with no external-format names.
    let (resp, _) = parse_responses(&s.handle_line(&req(2, "human:pcw_ui", json!({"op": "query", "query": {"query": "part_catalog"}}))));
    assert_eq!(resp["ok"], true);
    let parts = resp["result"]["parts"].as_array().unwrap();
    for id in ["capsule_mk2", "fuel_tank_medium", "engine_chem_m2", "parachute_canister", "crew_member"] {
        assert!(parts.iter().any(|p| p["id"] == id), "part_catalog missing {id}");
    }
    let eng = parts.iter().find(|p| p["id"] == "engine_chem_m2").unwrap();
    assert_eq!(eng["engine"]["kind"], "chemical");
    assert_eq!(eng["engine"]["thrust_vac"], 156000.0);
    assert_eq!(eng["engine"]["isp_vac"], 253.0);
    assert_eq!(eng["engine"]["thrust_dir_body"], json!({"x": 0.0, "y": 0.0, "z": -1.0}));
    assert_eq!(eng["category"], "engine");
    let crew = parts.iter().find(|p| p["id"] == "crew_member").unwrap();
    assert_eq!(crew["metadata"]["render"], "false");
    assert_eq!(crew["metadata"]["role"], "crew");
    // No JNO-specific names leak into the native catalog.
    let serialized = serde_json::to_string(&resp).unwrap();
    for forbidden in ["CommandPod4", "Fuselage1", "RocketEngine1", "Parachute1"] {
        assert!(!serialized.contains(forbidden), "catalog leaked external name {forbidden}");
    }

    // craft_analysis on the 3-part first-flight rocket.
    let (resp, _) = parse_responses(&s.handle_line(&req(3, "human:pcw_ui", json!({"op": "query", "query": {"query": "craft_analysis", "entity": 1}}))));
    assert_eq!(resp["ok"], true, "{resp}");
    let a = &resp["result"];
    assert_eq!(a["entity"], 1);
    assert_eq!(a["part_count"], 3);
    assert_eq!(a["wet_mass_kg"], 3060.0);
    assert_eq!(a["dry_mass_kg"], 1920.0);
    assert_eq!(a["propellant_kg"], 1140.0);
    assert_eq!(a["propellant_capacity_kg"], 1140.0);
    assert_eq!(a["engine_count"], 1);
    assert_eq!(a["total_thrust_vac_n"], 60000.0);
    assert_eq!(a["isp_vac_s"], 345.0);
    let g0 = 9.80665_f64;
    assert!((a["twr_sea_level"].as_f64().unwrap() - 60000.0 / (3060.0 * g0)).abs() < 1e-9);
    let dv_expected = 345.0 * g0 * (3060.0_f64 / 1920.0).ln();
    assert!((a["delta_v_vac_m_s"].as_f64().unwrap() - dv_expected).abs() < 1e-6);

    // After burning a few ticks: full-load wet_mass stays design value, propellant_kg decreases.
    let (resp, _) = parse_responses(&s.handle_line(&req(4, "human:pcw_ui", json!({"op": "command", "command": {"command": "send_input", "entity": 1, "throttle": 1.0}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(5, "human:pcw_ui", json!({"op": "command", "command": {"command": "step", "ticks": 1}}))));
    assert_eq!(resp["ok"], true);
    let (resp, _) = parse_responses(&s.handle_line(&req(6, "human:pcw_ui", json!({"op": "query", "query": {"query": "craft_analysis", "entity": 1}}))));
    assert_eq!(resp["result"]["wet_mass_kg"], 3060.0);
    assert!(resp["result"]["propellant_kg"].as_f64().unwrap() < 1140.0);

    // Unknown entity and non-vessel entity return structured errors.
    let (resp, _) = parse_responses(&s.handle_line(&req(7, "human:pcw_ui", json!({"op": "query", "query": {"query": "craft_analysis", "entity": 99}}))));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "invalid_argument");
    let mut sc: Value = serde_json::from_str(scenario).unwrap();
    sc["entities"][0]["kind"] = json!("structure");
    let mut non_vessel = EngineSession::from_scenario_json(&sc.to_string()).unwrap();
    let (resp, _) = parse_responses(&non_vessel.handle_line(&req(8, "human:pcw_ui", json!({"op": "query", "query": {"query": "craft_analysis", "entity": 1}}))));
    assert_eq!(resp["ok"], false);
    assert_eq!(resp["error"]["code"], "invalid_argument");
    assert!(resp["error"]["message"].as_str().unwrap().contains("not a vessel"));
}

#[test]
fn derived_clearance_respects_contact_radius_tag() {
    let base = include_str!("../../../scenarios/rocket_first_flight.json");
    // Entity starts at r = R_EARTH + 2.0 m: altitude = 2.0 m.
    for (radius, expected_clearance) in [(Some("2.0"), 0.0), (Some("5.0"), -3.0), (None, 2.0), (Some("bad"), 2.0)] {
        let mut sc: Value = serde_json::from_str(base).unwrap();
        let tags = sc["entities"][0]["tags"].as_object_mut().unwrap();
        match radius {
            Some(r) => {
                tags.insert("contact_radius".to_string(), json!(r));
            }
            None => {
                tags.remove("contact_radius");
            }
        }
        let mut s = EngineSession::from_scenario_json(&sc.to_string()).unwrap();
        let (resp, _) = parse_responses(&s.handle_line(&req(1, "human:pcw_ui", json!({"op": "query", "query": {"query": "derived", "entity": 1}}))));
        assert_eq!(resp["ok"], true, "{resp}");
        assert!((resp["result"]["altitude_m"].as_f64().unwrap() - 2.0).abs() < 1e-9);
        let clearance = resp["result"]["clearance_m"].as_f64().expect("clearance_m must be numeric for Earth entity");
        assert!(
            (clearance - expected_clearance).abs() < 1e-9,
            "radius={radius:?}: clearance {clearance} != {expected_clearance}"
        );
    }
    // Missing altitude (no central body) yields null clearance rather than a bogus number.
    let scenario = json!({
        "name": "root-only", "dt_core": 0.05, "root_name": "Barycenter", "granted": [], "frames": [], "domains": {},
        "entities": [{
            "name": "Free", "kind": "vessel", "frame": "Barycenter",
            "pos": {"x": 0.0, "y": 0.0, "z": 0.0}, "vel": {"x": 0.0, "y": 0.0, "z": 0.0},
            "attitude": {"w": 1.0, "x": 0.0, "y": 0.0, "z": 0.0},
            "mass": 100.0, "dry_mass": 100.0, "resources": {}, "parts": null, "engine": null,
            "throttle": 0.0, "tags": {"contact_radius": "1.0"}, "landed": false
        }]
    });
    let mut s = EngineSession::from_scenario_json(&scenario.to_string()).unwrap();
    let (resp, _) = parse_responses(&s.handle_line(&req(1, "human:pcw_ui", json!({"op": "query", "query": {"query": "derived", "entity": 1}}))));
    assert_eq!(resp["ok"], true, "{resp}");
    assert!(resp["result"]["altitude_m"].is_null());
    assert!(resp["result"]["clearance_m"].is_null());
}