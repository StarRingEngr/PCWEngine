//! C ABI binding (crates/pcw-protocol/include/pcw_protocol.h).
//! The core is pure Rust (std); this export exists for external verifier tools.

use crate::protocol::{error_line, EngineSession, PROTOCOL_VERSION};
use serde_json::Value;
use std::ffi::{c_char, c_void, CStr, CString};
use std::panic::{catch_unwind, AssertUnwindSafe};

const PROTOCOL_NAME_C: &[u8] = b"pcw/1\0";

pub struct PcwHandle {
    session: EngineSession,
    last_error: String,
    pending_events: Vec<String>,
}

fn cstr_to_string(p: *const c_char) -> Option<String> {
    if p.is_null() {
        return None;
    }
    unsafe { CStr::from_ptr(p) }.to_str().ok().map(|s| s.to_string())
}

fn to_c_string(s: String) -> *mut c_char {
    match CString::new(s) {
        Ok(c) => c.into_raw(),
        Err(_) => CString::new("{\"error\":\"string contained interior NUL\"}")
            .map(|c| c.into_raw())
            .unwrap_or(std::ptr::null_mut()),
    }
}

/// Protocol string "pcw/1" (static, do not free).
#[no_mangle]
pub extern "C" fn pcw_protocol_name() -> *const c_char {
    PROTOCOL_NAME_C.as_ptr() as *const c_char
}

#[no_mangle]
pub extern "C" fn pcw_protocol_version() -> u32 {
    PROTOCOL_VERSION
}

/// Create an engine session. `scenario_json` may be NULL for an empty session (only `hello` allowed
/// until a scenario is loaded with a config-permitted command). Returns NULL on allocation failure.
/// On invalid scenario JSON a handle is still returned but `pcw_request` reports `no_scenario_loaded`
/// and `pcw_last_error` carries the parse error.
#[no_mangle]
pub extern "C" fn pcw_create(scenario_json: *const c_char) -> *mut c_void {
    let res = catch_unwind(|| {
        let (session, err) = if scenario_json.is_null() {
            (Some(EngineSession::empty()), String::new())
        } else {
            match cstr_to_string(scenario_json) {
                None => (None, "scenario_json is not valid UTF-8".to_string()),
                Some(s) if s.trim().is_empty() => (Some(EngineSession::empty()), String::new()),
                Some(s) => match EngineSession::from_scenario_json(&s) {
                    Ok(sess) => (Some(sess), String::new()),
                    Err(e) => (None, format!("failed to load scenario: {e}")),
                },
            }
        };
        let handle = PcwHandle {
            session: session.unwrap_or_else(EngineSession::empty),
            last_error: err,
            pending_events: Vec::new(),
        };
        Box::into_raw(Box::new(handle)) as *mut c_void
    });
    res.unwrap_or(std::ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn pcw_destroy(handle: *mut c_void) {
    if handle.is_null() {
        return;
    }
    let _ = catch_unwind(AssertUnwindSafe(|| unsafe {
        drop(Box::from_raw(handle as *mut PcwHandle));
    }));
}

/// Send one request line. Returns a newly allocated JSON response string (free with pcw_string_free).
/// Event notifications produced by the request are queued for pcw_drain_events.
#[no_mangle]
pub extern "C" fn pcw_request(handle: *mut c_void, request_json: *const c_char) -> *mut c_char {
    let res = catch_unwind(AssertUnwindSafe(|| -> String {
        if handle.is_null() {
            return error_line(0, "invalid_handle", "handle is null".to_string(), None);
        }
        let handle = unsafe { &mut *(handle as *mut PcwHandle) };
        let Some(request) = cstr_to_string(request_json) else {
            handle.last_error = "request pointer is null or not UTF-8".to_string();
            return error_line(0, "bad_request", handle.last_error.clone(), None);
        };
        let lines = handle.session.handle_line(&request);
        let mut iter = lines.into_iter();
        let response = iter.next().unwrap_or_else(|| {
            error_line(0, "bad_request", "empty request".to_string(), None)
        });
        handle.pending_events.extend(iter);
        if let Ok(val) = serde_json::from_str::<Value>(&response) {
            if val.get("ok").and_then(|v| v.as_bool()) == Some(false) {
                if let Some(msg) = val
                    .get("error")
                    .and_then(|e| e.get("message"))
                    .and_then(|m| m.as_str())
                {
                    handle.last_error = msg.to_string();
                }
            }
        }
        response
    }));
    to_c_string(res.unwrap_or_else(|_| {
        error_line(0, "internal_panic", "internal panic in pcw_request".to_string(), None)
    }))
}

/// Drain queued event notifications as a JSON array of notification objects. Free with pcw_string_free.
#[no_mangle]
pub extern "C" fn pcw_drain_events(handle: *mut c_void) -> *mut c_char {
    let res = catch_unwind(AssertUnwindSafe(|| -> String {
        if handle.is_null() {
            return "[]".to_string();
        }
        let handle = unsafe { &mut *(handle as *mut PcwHandle) };
        let events: Vec<String> = handle.pending_events.drain(..).collect();
        if events.is_empty() {
            return "[]".to_string();
        }
        format!("[{}]", events.join(","))
    }));
    to_c_string(res.unwrap_or_else(|_| "[]".to_string()))
}

/// Last error message for this handle (newly allocated; free with pcw_string_free).
#[no_mangle]
pub extern "C" fn pcw_last_error(handle: *mut c_void) -> *mut c_char {
    if handle.is_null() {
        return to_c_string("handle is null".to_string());
    }
    let res = catch_unwind(AssertUnwindSafe(|| {
        let handle = unsafe { &*(handle as *const PcwHandle) };
        handle.last_error.clone()
    }));
    to_c_string(res.unwrap_or_else(|_| "internal panic".to_string()))
}

#[no_mangle]
pub extern "C" fn pcw_string_free(s: *mut c_char) {
    if s.is_null() {
        return;
    }
    let _ = catch_unwind(AssertUnwindSafe(|| unsafe {
        drop(CString::from_raw(s));
    }));
}