//! pcw-headless: CLI for running, validating, serving and verifying PCWEngine without a renderer.

use pcw_core::command::{Command, Query};
use pcw_core::recorder::{replay_recording, Recording};
use pcw_core::scenario::Scenario;
use pcw_core::simulation::Simulation;
use pcw_protocol::ipc::{serve_stdio, serve_tcp};
use pcw_protocol::{EngineSession, PROTOCOL_NAME, PROTOCOL_VERSION};
use pcw_verify::benches::run_all;
use pcw_verify::report::write_report;
use pcw_verify::scenarios::sample_scenarios;
use serde_json::json;
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::Instant;

const HELP: &str = r#"pcw-headless — PCWEngine headless CLI (Rust; core + protocol + verification)

USAGE:
  pcw-headless run [--scenario <file.json>] [--ticks <N> | --duration <s>] [--record <out.json>] [--quiet]
  pcw-headless record --scenario <file.json> --ticks <N> --out <recording.json> [--quiet]
  pcw-headless replay <recording.json>
  pcw-headless serve [--scenario <file.json>] [--tcp <addr>] [--script <file.jsonl>]
  pcw-headless craft-serve [--craft <package.json>] [--script <file.jsonl>]
  pcw-headless verify [--out <dir>] [--no-files]
  pcw-headless export-scenarios [--out <dir>] [--list]
  pcw-headless models [--scenario <file.json>]
  pcw-headless version
  pcw-headless help

  run      Load a scenario (default: built-in "orbit_24h"), advance fixed ticks, print a JSON summary.
  record   Same as run, but write a PCWRecording/1 file (--out required).
  replay   Re-run a PCWRecording/1 file and report checkpoint hash comparison.
  serve    JSON-lines engine protocol (pcw/1) over stdio, or TCP with --tcp; --script replays
           request lines from a file against a session and prints responses (useful for demos/tests).
  craft-serve  Standalone JSON-lines craft editor (pcw.craft/1): one request JSON per line, one
           response JSON per line on stdout (no logs mixed in). --craft pre-opens a package;
           --script processes request lines sequentially and exits. Ops: open, get_state,
           add_part, move_part, remove_part, set_property, set_stage_plan, undo, redo,
           save, save_as, close, quit.
  verify   Run the 8 executable benchmarks and write reports/verification_report.{md,json}.
           Thresholds are DRAFT and pending human sign-off (10_Verification.md).
  export-scenarios  Write the 10 built-in sample scenarios as JSON files.
"#;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match run(args) {
        Ok(code) => ExitCode::from(code),
        Err(e) => {
            eprintln!("error: {e}");
            ExitCode::from(1)
        }
    }
}

fn run(args: Vec<String>) -> Result<u8, String> {
    let Some(cmd) = args.first().map(|s| s.as_str()) else {
        print!("{HELP}");
        return Ok(0);
    };
    let rest = &args[1..];
    match cmd {
        "help" | "--help" | "-h" => {
            print!("{HELP}");
            Ok(0)
        }
        "version" | "--version" => {
            println!(
                "pcw-engine {} (pcw-core {}, protocol {} v{})",
                pcw_core::CORE_VERSION,
                pcw_core::CORE_VERSION,
                PROTOCOL_NAME,
                PROTOCOL_VERSION
            );
            Ok(0)
        }
        "run" => cmd_run(rest),
        "record" => cmd_record(rest),
        "replay" => cmd_replay(rest),
        "serve" => cmd_serve(rest),
        "craft-serve" => cmd_craft_serve(rest),
        "verify" => cmd_verify(rest),
        "export-scenarios" => cmd_export_scenarios(rest),
        "models" => cmd_models(rest),
        other => Err(format!("unknown command '{other}' (run `pcw-headless help`)")),
    }
}

fn flag_value(args: &[String], name: &str) -> Option<String> {
    let mut i = 0;
    while i < args.len() {
        if args[i] == name {
            return args.get(i + 1).cloned();
        }
        if let Some(v) = args[i].strip_prefix(&format!("{name}=")) {
            return Some(v.to_string());
        }
        i += 1;
    }
    None
}

fn has_flag(args: &[String], name: &str) -> bool {
    args.iter().any(|a| a == name)
}

fn resolve_path(p: &str) -> PathBuf {
    let path = PathBuf::from(p);
    if path.is_absolute() {
        path
    } else {
        std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")).join(path)
    }
}

fn load_scenario(args: &[String]) -> Result<(String, Scenario), String> {
    if let Some(file) = flag_value(args, "--scenario") {
        let path = resolve_path(&file);
        let text = std::fs::read_to_string(&path).map_err(|e| format!("read scenario '{}': {e}", path.display()))?;
        let sc: Scenario = serde_json::from_str(&text).map_err(|e| format!("parse scenario '{}': {e}", path.display()))?;
        let name = sc.name.clone();
        Ok((name, sc))
    } else {
        let sc = sample_scenarios().into_iter().next().ok_or("no built-in scenarios")?;
        let name = sc.name.clone();
        Ok((name, sc))
    }
}

fn default_ticks(sc: &Scenario) -> u64 {
    (10.0 / sc.dt_core).round().max(1.0) as u64
}

fn write_recording(rec: &Recording, out: &str) -> Result<PathBuf, String> {
    let path = resolve_path(out);
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("create '{}': {e}", parent.display()))?;
    }
    let text = serde_json::to_string(rec).map_err(|e| format!("serialize recording: {e}"))?;
    std::fs::write(&path, text).map_err(|e| format!("write '{}': {e}", path.display()))?;
    Ok(path)
}

/// Advance `total_ticks` fixed ticks while applying tick-indexed scripted commands from the
/// scenario (`scenario.commands`, e.g. pilot inputs for `run`/`record`). Commands are routed through
/// the normal command bus/audit path, and are captured by an active recording so replay reproduces them.
/// Commands due at the final tick are applied before returning (mirrors replayed final-tick commands).
fn advance_with_scripted_commands(sim: &mut Simulation, total_ticks: u64) -> Result<u64, String> {
    let mut script = sim.scenario.commands.clone();
    script.sort_by_key(|c| c.tick);
    let target = sim.world.tick + total_ticks;
    let mut cursor = 0usize;
    let mut executed = 0u64;
    loop {
        let t = sim.world.tick;
        while cursor < script.len() && script[cursor].tick <= t {
            let c = &script[cursor];
            if c.tick < t {
                return Err(format!(
                    "scenario scripted command at tick {} was missed (current tick {t})",
                    c.tick
                ));
            }
            sim.execute(&c.source, c.command.clone()).map_err(|e| {
                format!(
                    "scenario scripted command at tick {} from '{}' failed: {e}",
                    c.tick, c.source
                )
            })?;
            cursor += 1;
        }
        if sim.world.tick >= target {
            break;
        }
        sim.step_one_tick()?;
        executed += 1;
    }
    Ok(executed)
}

fn cmd_run(args: &[String]) -> Result<u8, String> {
    let quiet = has_flag(args, "--quiet");
    let (name, sc) = load_scenario(args)?;
    let dt = sc.dt_core;
    let ticks: u64 = if let Some(t) = flag_value(args, "--ticks") {
        t.parse().map_err(|_| "--ticks must be an integer".to_string())?
    } else if let Some(d) = flag_value(args, "--duration") {
        let secs: f64 = d.parse().map_err(|_| "--duration must be a number".to_string())?;
        (secs / dt).round().max(1.0) as u64
    } else {
        default_ticks(&sc)
    };
    let record_out = flag_value(args, "--record");
    let start = Instant::now();
    let mut sim = Simulation::new(&sc)?;
    if record_out.is_some() {
        sim.execute(
            "human:cli",
            Command::RecordStart {
                label: Some(format!("headless_run:{name}")),
                checkpoint_interval: Some((ticks / 20).max(1)),
            },
        )?;
    }
    advance_with_scripted_commands(&mut sim, ticks)?;
    if record_out.is_some() {
        sim.execute("human:cli", Command::RecordStop)?;
    }
    let wall = start.elapsed().as_secs_f64();
    let mut summary = json!({
        "command": "run",
        "scenario": name,
        "dt_core_s": dt,
        "ticks_requested": ticks,
        "ticks_executed": sim.world.tick,
        "sim_time_s": sim.world.coord_time,
        "state_hash": format!("{:016x}", sim.state_hash()),
        "events_hash": format!("{:016x}", sim.events_hash()),
        "events_total": sim.world.events.events.len(),
        "wall_seconds": wall,
        "avg_tick_us": if ticks > 0 { wall * 1e6 / ticks as f64 } else { 0.0 },
        "entities": sim.world.state.len(),
    });
    if let Some(out) = record_out {
        let rec = sim.last_recording.clone().ok_or("recording missing after RecordStop")?;
        let path = write_recording(&rec, &out)?;
        summary["recording"] = json!({
            "path": path.display().to_string(),
            "commands": rec.commands.len(),
            "checkpoints": rec.checkpoints.len(),
            "total_ticks": rec.total_ticks,
        });
    }
    if !quiet {
        println!("{}", serde_json::to_string_pretty(&summary).unwrap());
    }
    Ok(0)
}

fn cmd_record(args: &[String]) -> Result<u8, String> {
    let mut run_args: Vec<String> = vec!["run".to_string()];
    run_args.extend(args.iter().cloned());
    if !has_flag(args, "--out") {
        return Err("record requires --out <recording.json>".to_string());
    }
    let out = flag_value(args, "--out").unwrap();
    run_args.push("--record".to_string());
    run_args.push(out);
    cmd_run(&run_args)
}

fn cmd_replay(args: &[String]) -> Result<u8, String> {
    let file = args
        .iter()
        .find(|a| !a.starts_with("--"))
        .ok_or("replay requires a recording file argument")?;
    let path = resolve_path(file);
    let text = std::fs::read_to_string(&path).map_err(|e| format!("read recording '{}': {e}", path.display()))?;
    let rec: Recording = serde_json::from_str(&text).map_err(|e| format!("parse recording '{}': {e}", path.display()))?;
    let report = replay_recording(&rec)?;
    println!("{}", serde_json::to_string_pretty(&report).unwrap());
    Ok(if report.ok { 0 } else { 3 })
}

fn cmd_serve(args: &[String]) -> Result<u8, String> {
    if let Some(script) = flag_value(args, "--script") {
        let path = resolve_path(&script);
        let text = std::fs::read_to_string(&path).map_err(|e| format!("read script '{}': {e}", path.display()))?;
        let mut session = if has_flag(args, "--empty") {
            EngineSession::empty()
        } else {
            let (_, sc) = load_scenario(args)?;
            EngineSession::from_scenario(&sc)?
        };
        for (i, line) in text.lines().enumerate() {
            let line = line.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let outs = session.handle_line(line);
            for msg in outs {
                println!("{msg}");
            }
            let _ = i;
        }
        return Ok(0);
    }
    if let Some(addr) = flag_value(args, "--tcp") {
        let (_, sc) = load_scenario(args)?;
        serve_tcp(&addr, Some(&sc))?;
        return Ok(0);
    }
    let mut session = if has_flag(args, "--empty") {
        EngineSession::empty()
    } else {
        let (_, sc) = load_scenario(args)?;
        EngineSession::from_scenario(&sc)?
    };
    serve_stdio(&mut session)?;
    Ok(0)
}

fn cmd_craft_serve(args: &[String]) -> Result<u8, String> {
    use pcw_core::craft_edit::CraftEditor;
    use std::io::{BufRead, Write};
    let mut editor = CraftEditor::new();
    if let Some(craft_path) = flag_value(args, "--craft") {
        editor.preopen(&resolve_path(&craft_path).to_string_lossy())?;
    }
    let mut out = std::io::stdout();
    let emit = |out: &mut std::io::Stdout, line: &str| -> Result<(), String> {
        writeln!(out, "{line}").map_err(|e| format!("stdout: {e}"))?;
        out.flush().map_err(|e| format!("stdout flush: {e}"))
    };
    if let Some(script) = flag_value(args, "--script") {
        let path = resolve_path(&script);
        let text = std::fs::read_to_string(&path).map_err(|e| format!("read script '{}': {e}", path.display()))?;
        for line in text.lines() {
            let line = line.trim();
            if line.is_empty() {
                continue;
            }
            let resp = match serde_json::from_str::<serde_json::Value>(line) {
                Ok(req) => editor.handle_request(req),
                Err(e) => pcw_core::craft_edit::error_json(
                    serde_json::Value::Null,
                    "invalid_json",
                    &format!("invalid request JSON: {e}"),
                    0,
                ),
            };
            let s = serde_json::to_string(&resp).map_err(|e| e.to_string())?;
            emit(&mut out, &s)?;
            if editor.is_closing() {
                break;
            }
        }
        return Ok(0);
    }
    let stdin = std::io::stdin();
    for line in stdin.lock().lines() {
        let line = line.map_err(|e| format!("stdin: {e}"))?;
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let resp = match serde_json::from_str::<serde_json::Value>(line) {
            Ok(req) => editor.handle_request(req),
            Err(e) => pcw_core::craft_edit::error_json(
                serde_json::Value::Null,
                "invalid_json",
                &format!("invalid request JSON: {e}"),
                0,
            ),
        };
        let s = serde_json::to_string(&resp).map_err(|e| e.to_string())?;
        emit(&mut out, &s)?;
        if editor.is_closing() {
            break;
        }
    }
    Ok(0)
}

fn cmd_verify(args: &[String]) -> Result<u8, String> {
    let no_files = has_flag(args, "--no-files");
    let out_dir = resolve_path(&flag_value(args, "--out").unwrap_or_else(|| "reports".to_string()));
    let report = run_all();
    println!("PCWEngine verification — {} / {} passed (AI self-test)", report.passed_count, report.total_count);
    println!(
        "{:<4} {:<24} {:>18} {:<6} {:>8}  {}",
        "ID", "NAME", "VALUE", "UNIT", "STATUS", "DETAIL"
    );
    let mut passed_all = true;
    for r in &report.results {
        passed_all &= r.passed;
        let value = if r.value.is_nan() {
            "NaN".to_string()
        } else if r.value != 0.0 && (r.value.abs() < 1e-3 || r.value.abs() >= 1e6) {
            format!("{:.4e}", r.value)
        } else {
            format!("{:.6}", r.value)
        };
        println!(
            "{:<4} {:<24} {:>18} {:<6} {:>8}  {} {} {}",
            format!("B{}", r.id),
            r.name,
            value,
            r.unit,
            if r.passed { "PASS" } else { "FAIL" },
            r.comparator,
            r.threshold,
            r.threshold_status
        );
        if !r.passed {
            if let Some(err) = r.details.get("error").and_then(|v| v.as_str()) {
                println!("     error: {err}");
            }
        }
    }
    if !no_files {
        let (md, json_path) = write_report(&report, &out_dir)?;
        println!("report: {}", md.display());
        println!("json:   {}", json_path.display());
    }
    println!("NOTE: thresholds are DRAFT values pending human sign-off (see 10_Verification.md / 12_OpenItems.md).");
    Ok(if passed_all { 0 } else { 2 })
}

fn cmd_export_scenarios(args: &[String]) -> Result<u8, String> {
    let list_only = has_flag(args, "--list");
    let out_dir = resolve_path(&flag_value(args, "--out").unwrap_or_else(|| "scenarios".to_string()));
    if !list_only {
        std::fs::create_dir_all(&out_dir).map_err(|e| format!("create '{}': {e}", out_dir.display()))?;
    }
    let mut names = Vec::new();
    for sc in sample_scenarios() {
        let name = sc.name.clone();
        let path = out_dir.join(format!("{name}.json"));
        if !list_only {
            let text = serde_json::to_string_pretty(&sc).map_err(|e| e.to_string())?;
            std::fs::write(&path, text).map_err(|e| format!("write '{}': {e}", path.display()))?;
        }
        println!("{name} ({})", sc.entities.len());
        names.push(name);
    }
    if !list_only {
        let index = json!({
            "scenarios": names,
            "format": "PCWScenario/1",
            "generated_by": "pcw-headless export-scenarios",
        });
        std::fs::write(out_dir.join("index.json"), serde_json::to_string_pretty(&index).unwrap()).map_err(|e| e.to_string())?;
    }
    Ok(0)
}

fn cmd_models(args: &[String]) -> Result<u8, String> {
    let (_, sc) = load_scenario(args)?;
    let mut sim = Simulation::new(&sc)?;
    let models = sim.query("human:cli", Query::Models)?;
    println!("{}", serde_json::to_string_pretty(&models).unwrap());
    Ok(0)
}

