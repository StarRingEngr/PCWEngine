"""Command line interface: ``py -m pcwformats <command> ...`` (set PYTHONPATH=tools from repo root)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import PcwFormatError, compile_jno_xml, export_jno_xml, inspect_package, load_craft, load_package
from .schema import validate_package, write_package


def _cmd_compile(args: argparse.Namespace) -> int:
    package = compile_jno_xml(args.input)
    write_package(package, args.output)
    craft = package["craft"]
    print(f"compiled {args.input} -> {args.output}: {len(craft['parts'])} parts, {len(craft['warnings'])} warnings")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    package = load_craft(args.file)
    summary = inspect_package(package)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    package = load_package(args.file)
    errors = validate_package(package)
    if errors:
        print(f"INVALID: {args.file}", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    craft = package["craft"]
    print(f"OK: {args.file} ({craft['name']}, {len(craft['parts'])} parts, {len(craft['warnings'])} warnings)")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    export_jno_xml(args.package, args.output)
    print(f"exported {args.package} -> {args.output}")
    return 0


def _cmd_coverage(args: argparse.Namespace) -> int:
    from .jno.coverage import render_coverage_markdown, scan_jno_dir

    report = scan_jno_dir(args.jno_dir)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        md = Path(args.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(render_coverage_markdown(report), encoding="utf-8")
    print(
        f"scanned {report['files_total']} files: ok={report['files_parsed_ok']} failed={report['files_failed']} "
        f"parts={report['total_parts']} supported={report['supported_parts']} placeholder={report['placeholder_parts']}"
    )
    return 0 if report["files_failed"] == 0 else 2


def _cmd_scenario(args: argparse.Namespace) -> int:
    package = load_package(args.package)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(package["scenario"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote scenario {package['scenario']['name']} -> {out}")
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    from .benchmark import render_benchmark_markdown, render_nozzle_markdown, run_benchmark

    result = run_benchmark(args.package, args.headless)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        md = Path(args.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(render_benchmark_markdown(result), encoding="utf-8")
    if getattr(args, "nozzle_markdown", None):
        nz = Path(args.nozzle_markdown)
        nz.parent.mkdir(parents=True, exist_ok=True)
        nz.write_text(render_nozzle_markdown(result), encoding="utf-8")
    checks = result["checks"]
    failed = [k for k, v in checks.items() if not v]
    print(f"benchmark: 30s altitude={result['summary']['altitude_30s_m']:.1f} m, checks={'PASS' if not failed else 'FAIL ' + ','.join(failed)}")
    return 0 if not failed else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pcwformats", description="PCWEngine native craft format tools (pcw.craft/1)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("compile", help="compile JNO XML -> native pcw.craft/1 package")
    p.add_argument("input", help="input JNO .xml file")
    p.add_argument("-o", "--output", required=True, help="output .pcwcraft.json path")
    p.set_defaults(func=_cmd_compile)

    p = sub.add_parser("inspect", help="print summary JSON for native package or JNO XML")
    p.add_argument("file")
    p.set_defaults(func=_cmd_inspect)

    p = sub.add_parser("validate", help="validate a native .pcwcraft.json package")
    p.add_argument("file")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("export", help="export an unmodified imported package back to JNO XML")
    p.add_argument("package")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(func=_cmd_export)

    p = sub.add_parser("coverage", help="read-only coverage scan over a JNO CraftDesigns directory")
    p.add_argument("jno_dir")
    p.add_argument("-o", "--output", required=True, help="coverage JSON report path")
    p.add_argument("--markdown", default=None, help="optional coverage Markdown report path")
    p.set_defaults(func=_cmd_coverage)

    p = sub.add_parser("scenario", help="extract the embedded scenario JSON from a package")
    p.add_argument("package")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(func=_cmd_scenario)

    p = sub.add_parser("benchmark", help="run the 30 s headless flight benchmark from a package")
    p.add_argument("package")
    p.add_argument("--headless", default="target/release/pcw-headless.exe", help="pcw-headless executable path")
    p.add_argument("-o", "--output", required=True, help="benchmark JSON output path")
    p.add_argument("--markdown", default=None, help="optional benchmark Markdown output path")
    p.add_argument("--nozzle-markdown", default=None, help="optional engine nozzle table Markdown output path")
    p.set_defaults(func=_cmd_benchmark)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (PcwFormatError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - CLI guard for unexpected adapter failures
        print(f"internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())