//! Local IPC transports: JSON lines over stdio (one response/notification per line) and optional TCP.

use crate::protocol::{EngineSession, PROTOCOL_NAME};
use pcw_core::scenario::Scenario;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;

/// Serve an engine session over stdin/stdout (one JSON message per line). Returns on EOF.
pub fn serve_stdio(session: &mut EngineSession) -> Result<(), String> {
    let stdin = std::io::stdin();
    let stdout = std::io::stdout();
    let reader = stdin.lock();
    let mut writer = stdout.lock();
    for line in reader.lines() {
        let line = line.map_err(|e| format!("read stdin: {e}"))?;
        let out = session.handle_line(&line);
        for msg in out {
            writeln!(writer, "{msg}").map_err(|e| format!("write stdout: {e}"))?;
        }
        writer.flush().map_err(|e| format!("flush stdout: {e}"))?;
    }
    Ok(())
}

/// Optional TCP transport: each accepted connection is served sequentially with its own
/// EngineSession created from the same human-provided initial scenario.
pub fn serve_tcp(addr: &str, initial_scenario: Option<&Scenario>) -> Result<(), String> {
    let listener = TcpListener::bind(addr).map_err(|e| format!("bind {addr}: {e}"))?;
    let local = listener.local_addr().map_err(|e| e.to_string())?;
    eprintln!("[pcw-protocol/{PROTOCOL_NAME}] listening on {local}");
    for stream in listener.incoming() {
        let stream = match stream {
            Ok(s) => s,
            Err(e) => {
                eprintln!("[pcw-protocol] accept error: {e}");
                continue;
            }
        };
        let peer = stream.peer_addr().map(|a| a.to_string()).unwrap_or_else(|_| "?".to_string());
        let mut session = match initial_scenario {
            Some(sc) => match EngineSession::from_scenario(sc) {
                Ok(s) => s,
                Err(e) => {
                    eprintln!("[pcw-protocol] session init error: {e}");
                    continue;
                }
            },
            None => EngineSession::empty(),
        };
        if let Err(e) = serve_stream(&mut session, stream) {
            eprintln!("[pcw-protocol] connection {peer} ended: {e}");
        }
    }
    Ok(())
}

fn serve_stream(session: &mut EngineSession, stream: std::net::TcpStream) -> Result<(), String> {
    let read_stream = stream.try_clone().map_err(|e| e.to_string())?;
    let mut reader = BufReader::new(read_stream);
    let mut writer = stream;
    let mut line = String::new();
    loop {
        line.clear();
        let n = reader.read_line(&mut line).map_err(|e| e.to_string())?;
        if n == 0 {
            return Ok(());
        }
        let out = session.handle_line(&line);
        for msg in out {
            writer
                .write_all(msg.as_bytes())
                .and_then(|_| writer.write_all(b"\n"))
                .and_then(|_| writer.flush())
                .map_err(|e| e.to_string())?;
        }
    }
}