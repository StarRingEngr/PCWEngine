"""Read-only JNO corpus coverage scanner and report writer."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..schema import PCW_CRAFT_FORMAT
from . import mapping
from .compiler import compile_document
from .parser import parse_file


def scan_jno_dir(jno_dir: str | Path) -> dict[str, Any]:
    """Compile every ``*.xml`` under ``jno_dir`` (never writes there) and aggregate statistics."""
    root = Path(jno_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"JNO directory not found: {root}")
    files = sorted(root.rglob("*.xml"), key=lambda p: p.relative_to(root).as_posix())
    version_files: Counter[str] = Counter()
    version_parts: Counter[str] = Counter()
    file_part_types: dict[str, set[str]] = {}
    part_type_occurrences: Counter[str] = Counter()
    part_type_supported_parts: Counter[str] = Counter()
    part_type_placeholder_parts: Counter[str] = Counter()
    part_type_def: dict[str, str] = {}
    part_type_supported: dict[str, bool] = {}
    part_type_reason: dict[str, str] = {}
    total_parts = 0
    supported_parts = 0
    placeholder_parts = 0
    warning_by_code: Counter[str] = Counter()
    files_report: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    parsed_ok = 0
    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            doc = parse_file(path)
            pkg = compile_document(doc)
            craft = pkg["craft"]
            warnings = list(craft.get("warnings", []))
            parts = craft.get("parts", [])
            xml_version = doc.xml_version if doc.xml_version is not None else "unknown"
            version_files[str(xml_version)] += 1
            version_parts[str(xml_version)] += len(parts)
            n_supported = 0
            n_placeholder = 0
            local_types: set[str] = set()
            for part in doc.parts:
                mp = mapping.map_part(part.part_type)
                pt = part.part_type
                local_types.add(pt)
                part_type_occurrences[pt] += 1
                part_type_def.setdefault(pt, mp.native_def)
                part_type_supported[pt] = mp.supported
                if mp.reason:
                    part_type_reason.setdefault(pt, mp.reason)
                if mp.supported:
                    n_supported += 1
                    part_type_supported_parts[pt] += 1
                else:
                    n_placeholder += 1
                    part_type_placeholder_parts[pt] += 1
            for pt in local_types:
                file_part_types.setdefault(pt, set()).add(rel)
            total_parts += len(parts)
            supported_parts += n_supported
            placeholder_parts += n_placeholder
            for w in warnings:
                code = w.split(":", 1)[0].strip()
                warning_by_code[code] += 1
            parsed_ok += 1
            files_report.append(
                {
                    "file": rel,
                    "ok": True,
                    "xml_version": doc.xml_version,
                    "part_count": len(parts),
                    "supported_parts": n_supported,
                    "placeholder_parts": n_placeholder,
                    "warning_count": len(warnings),
                    "warnings": warnings,
                }
            )
        except Exception as exc:  # noqa: BLE001 - coverage must never crash on a single file
            failures.append({"file": rel, "error": f"{type(exc).__name__}: {exc}"})
            files_report.append(
                {
                    "file": rel,
                    "ok": False,
                    "xml_version": None,
                    "part_count": 0,
                    "supported_parts": 0,
                    "placeholder_parts": 0,
                    "warning_count": 1,
                    "warnings": [f"parse_or_compile_error: {type(exc).__name__}: {exc}"],
                }
            )

    part_types = {}
    for pt in sorted(part_type_occurrences):
        part_types[pt] = {
            "occurrences": part_type_occurrences[pt],
            "files": len(file_part_types.get(pt, set())),
            "native_def": part_type_def.get(pt),
            "supported": bool(part_type_supported.get(pt)),
            "reason": part_type_reason.get(pt),
        }
    unknown_types = [
        {"part_type": pt, "occurrences": info["occurrences"], "reason": info["reason"]}
        for pt, info in part_types.items()
        if not info["supported"]
    ]
    top_part_types = sorted(
        ({"part_type": pt, **info} for pt, info in part_types.items()),
        key=lambda x: (-x["occurrences"], x["part_type"]),
    )
    return {
        "format": "pcwforms.coverage/1",
        "native_format": PCW_CRAFT_FORMAT,
        "source_dir": str(root),
        "files_total": len(files),
        "files_parsed_ok": parsed_ok,
        "files_failed": len(failures),
        "failures": failures,
        "total_parts": total_parts,
        "supported_parts": supported_parts,
        "placeholder_parts": placeholder_parts,
        "mapped_supported_part_types": sum(1 for v in part_types.values() if v["supported"]),
        "placeholder_part_types": len(unknown_types),
        "xml_versions": {
            k: {"files": version_files[k], "parts": version_parts[k]}
            for k in sorted(version_files, key=lambda s: (s == "unknown", s))
        },
        "part_type_count": len(part_types),
        "part_types": part_types,
        "top_part_types": top_part_types[:30],
        "unknown_types": sorted(unknown_types, key=lambda x: (-x["occurrences"], x["part_type"])),
        "warnings_by_code": dict(sorted(warning_by_code.items())),
        "files": files_report,
    }


def render_coverage_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# JNO 语料覆盖度报告（只读扫描）")
    lines.append("")
    lines.append(f"- 源目录：`{report['source_dir']}`")
    lines.append(f"- 文件总数：**{report['files_total']}**；解析/编译成功：**{report['files_parsed_ok']}**；失败：**{report['files_failed']}**")
    lines.append(f"- 零件总数：**{report['total_parts']}**；映射到原生功能零件：**{report['supported_parts']}**；占位/通用 `truss`：**{report['placeholder_parts']}**")
    lines.append(f"- partType 种类：**{report['part_type_count']}**（支持功能类 {report['mapped_supported_part_types']} 种，占位 {report['placeholder_part_types']} 种）")
    lines.append("")
    lines.append("## xmlVersion 分布")
    lines.append("")
    lines.append("| xmlVersion | 文件数 | 零件数 |")
    lines.append("|---|---:|---:|")
    for ver, info in report["xml_versions"].items():
        lines.append(f"| {ver} | {info['files']} | {info['parts']} |")
    lines.append("")
    lines.append("## partType 出现次数 Top 30")
    lines.append("")
    lines.append("| partType | 文件数 | 出现次数 | 原生 def | 支持 | 说明 |")
    lines.append("|---|---:|---:|---|---|---|")
    for info in report["top_part_types"]:
        lines.append(
            f"| `{info['part_type']}` | {info['files']} | {info['occurrences']} | `{info['native_def']}` | "
            f"{'是' if info['supported'] else '否（占位）'} | {info['reason'] or '原生功能映射'} |"
        )
    lines.append("")
    lines.append("## 未支持/占位零件类型")
    lines.append("")
    if not report["unknown_types"]:
        lines.append("（无）")
    else:
        lines.append("| partType | 出现次数 | 原因 |")
        lines.append("|---|---:|---|")
        for info in report["unknown_types"]:
            lines.append(f"| `{info['part_type']}` | {info['occurrences']} | {info['reason']} |")
    lines.append("")
    lines.append("## 每文件 warnings 汇总")
    lines.append("")
    lines.append(f"- warning 总数（按 code 聚合）：{json.dumps(report['warnings_by_code'], ensure_ascii=False)}")
    lines.append("")
    lines.append("| 文件 | 零件 | 支持 | 占位 | warnings 数 | warning codes |")
    lines.append("|---|---:|---:|---:|---:|---|")
    for entry in report["files"]:
        codes = sorted({w.split(":", 1)[0].strip() for w in entry["warnings"]})
        if not entry["ok"]:
            codes = ["PARSE_OR_COMPILE_ERROR"]
        lines.append(
            f"| `{entry['file']}` | {entry['part_count']} | {entry['supported_parts']} | "
            f"{entry['placeholder_parts']} | {entry['warning_count']} | {', '.join(codes) or '-'} |"
        )
    if report["failures"]:
        lines.append("")
        lines.append("## 失败文件")
        lines.append("")
        for f in report["failures"]:
            lines.append(f"- `{f['file']}`: {f['error']}")
    lines.append("")
    return "\n".join(lines)