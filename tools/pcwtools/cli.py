"""Command line helpers for PCWEngine (standard library only)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from .protocol import EngineClient, PROTOCOL_NAME, PROTOCOL_VERSION

REPO_ROOT = Path(__file__).resolve().parents[2]


def find_exe(root: Path, explicit: Optional[str] = None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = Path.cwd() / p
        if not p.exists():
            raise SystemExit(f"error: executable not found: {p}")
        return p
    names = ["pcw-headless.exe", "pcw-headless"]
    candidates: list[Path] = []
    for profile in ("release", "debug"):
        for name in names:
            candidates.append(root / "target" / profile / name)
    for c in candidates:
        if c.exists():
            return c
    raise SystemExit(
        "error: pcw-headless binary not found; build it first: cargo build --release -p pcw-headless"
    )


def cmd_verify(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    exe = find_exe(root, args.exe)
    out_dir = Path(args.out) if Path(args.out).is_absolute() else root / args.out
    proc = subprocess.run([str(exe), "verify", "--out", str(out_dir)], cwd=str(root))
    report_path = out_dir / "verification_report.json"
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        print()
        print(f"python summary: {report['passed_count']}/{report['total_count']} passed; draft_thresholds={report['draft_thresholds']}")
        print(f"report: {out_dir / 'verification_report.md'}")
    return proc.returncode


def print_summary(report: dict[str, Any]) -> None:
    print(f"report {report.get('report_version')}  core {report.get('engine_version')}  {report.get('generated_utc')}")
    print(f"passed {report.get('passed_count')}/{report.get('total_count')}  all={report.get('passed_all')}  draft_thresholds={report.get('draft_thresholds')}")
    print(f"{'id':<4} {'name':<24} {'value':>14} {'unit':<6} {'status':<6} threshold")
    for r in report.get("results", []):
        val = r.get("value")
        val_s = f"{val:.4e}" if isinstance(val, (int, float)) and val != 0 and (abs(val) < 1e-3 or abs(val) >= 1e6) else f"{val:.6f}" if isinstance(val, (int, float)) else str(val)
        print(
            f"B{r['id']:<3} {r['name']:<24} {val_s:>14} {r['unit']:<6} "
            f"{'PASS' if r['passed'] else 'FAIL':<6} {r['comparator']} {r['threshold']}"
        )
        if not r.get("passed"):
            detail = r.get("details") or {}
            if isinstance(detail, dict) and detail.get("error"):
                print(f"     error: {detail['error']}")
    for note in report.get("notes", []):
        print(f"note: {note}")


def cmd_summary(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    path = Path(args.report)
    if not path.is_absolute():
        path = root / path
    if not path.exists():
        raise SystemExit(f"error: report not found: {path} (run `python -m pcwtools verify` first)")
    report = json.loads(path.read_text(encoding="utf-8"))
    print_summary(report)
    return 0 if report.get("passed_all") else 2


def cmd_export_scenarios(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    exe = find_exe(root, args.exe)
    out_dir = Path(args.out) if Path(args.out).is_absolute() else root / args.out
    cmd = [str(exe), "export-scenarios", "--out", str(out_dir)]
    if args.list:
        cmd.append("--list")
    return subprocess.run(cmd, cwd=str(root)).returncode


def cmd_demo_client(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    exe = find_exe(root, args.exe)
    scenario = args.scenario
    if scenario and not Path(scenario).is_absolute():
        scenario = str(root / scenario)
    with EngineClient(exe, scenario=scenario, source="ai:agent") as client:
        hello = client.hello("pcwtools-demo")
        print(f"connected: protocol={hello['protocol']} v{hello['protocol_version']} scenario={hello.get('scenario')}")
        print(f"permissions: {hello['permissions']}")
        before = client.telemetry()
        print(f"tick before: {before['tick']}  coord_time_s={before.get('coord_time_s')}")
        stepped = client.step(args.ticks)
        print(f"step -> tick {stepped['tick']}  state_hash={stepped.get('state_hash')}")
        after = client.telemetry()
        print(f"tick after: {after['tick']}  coord_time_s={after.get('coord_time_s')}")
        ev = client.events()
        print(f"events total: {ev.get('count', len(ev.get('events', [])))}")
        try:
            client.command({"command": "set_state", "entity": 1, "mass": 1.0})
            print("unexpected: set_state allowed without permission")
        except Exception as e:  # ProtocolError
            print(f"default-deny verified: {e}")
        client.command(
            {"command": "grant_permission", "permission": "state_modify", "grant": True, "reason": "pcwtools demo"},
            source="human:pcwtools",
        )
        res = client.command({"command": "set_state", "entity": 1, "mass": 1234.5})
        print(f"after human grant set_state -> mass={res.get('mass')}")
        audit = client.query({"query": "audit", "limit": 100})
        denied = sum(1 for e in audit.get("entries", []) if not e.get("allowed"))
        allowed = sum(1 for e in audit.get("entries", []) if e.get("allowed"))
        print(f"audit: {allowed} allowed / {denied} denied (total recorded {audit.get('total_entries')})")
    return 0


def cmd_repl(args: argparse.Namespace) -> int:
    from .repl import run_repl

    root = Path(args.root).resolve()
    exe = find_exe(root, args.exe)
    scenario = args.scenario
    if scenario is None:
        default = root / "scenarios" / "rocket_assembly_launch.json"
        if default.exists():
            scenario = str(default)
    return run_repl(exe, scenario=scenario, root=root)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pcwtools", description="PCWEngine helper tools (delegates to pure-Rust engine)")
    p.add_argument("--root", default=str(REPO_ROOT), help="repository root (default: auto-detected)")
    p.add_argument("--exe", default=None, help="path to pcw-headless binary (default: auto-detect)")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("verify", help="run pcw-headless verify and summarize the JSON report")
    v.add_argument("--out", default="reports")
    v.set_defaults(func=cmd_verify)

    s = sub.add_parser("summary", help="print an existing verification report")
    s.add_argument("--report", default="reports/verification_report.json")
    s.set_defaults(func=cmd_summary)

    e = sub.add_parser("export-scenarios", help="export built-in scenarios to JSON files")
    e.add_argument("--out", default="scenarios")
    e.add_argument("--list", action="store_true")
    e.set_defaults(func=cmd_export_scenarios)

    d = sub.add_parser("demo-client", help="exercise the pcw/1 protocol via stdio IPC")
    d.add_argument("--scenario", default=None, help="scenario JSON file (default: engine built-in)")
    d.add_argument("--ticks", type=int, default=20)
    d.set_defaults(func=cmd_demo_client)

    r = sub.add_parser("repl", help="interactive human test console over the pcw/1 stdio protocol")
    r.add_argument("--scenario", default=None, help="scenario JSON file (default: scenarios/rocket_assembly_launch.json if present)")
    r.set_defaults(func=cmd_repl)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    # allow --root/--exe after the subcommand too
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())