//! PCWProtocol: versioned command/query/event protocol over local IPC (stdio / TCP JSON lines)
//! plus a C ABI binding (cdylib / staticlib). No Python, no CLR inside the core.

pub mod cabi;
pub mod ipc;
pub mod protocol;

pub use protocol::{
    EngineSession, Notification, ProtocolError, Request, RequestPayload, Response, PROTOCOL_NAME,
    PROTOCOL_VERSION,
};