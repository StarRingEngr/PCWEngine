"""PCWEngine native craft format tools (``pcw.craft/1``) and pluggable format adapters.

Public API (stable, consumed by UI / tools):

- :func:`load_craft` — load a native ``.pcwcraft.json`` package or compile a JNO XML file.
- :func:`compile_jno_xml` — JNO XML -> native ``pcw.craft/1`` package (temporary bridge).
- :func:`export_jno_xml` — native package -> JNO XML (best-effort round-trip for unmodified imports).
- :func:`validate_package` — return a list of human-readable schema/semantic errors.
- :class:`PcwFormatError` — raised for invalid input or unsupported operations.

``schema.py`` and this module deliberately contain no JNO-specific concepts; all external
format knowledge lives under ``pcwformats.jno``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schema import (
    PCW_CRAFT_FORMAT,
    PcwFormatError,
    load_package,
    summarize_package,
    validate,
    validate_package,
    write_package,
)

__all__ = [
    "PCW_CRAFT_FORMAT",
    "PcwFormatError",
    "compile_jno_xml",
    "export_jno_xml",
    "inspect_package",
    "load_craft",
    "load_package",
    "validate",
    "validate_package",
    "write_package",
]


def compile_jno_xml(xml_path: str | Path) -> dict[str, Any]:
    """Compile a JNO XML craft file into a native ``pcw.craft/1`` package."""
    from .jno.compiler import compile_jno_xml as _compile

    return _compile(Path(xml_path))


def export_jno_xml(package: dict[str, Any] | str | Path, out_path: str | Path) -> None:
    """Export a native package to JNO XML. Only lossless round-trip of unmodified imports is
    supported; any edited or native-origin craft raises :class:`PcwFormatError`."""
    from .jno.exporter import export_jno_xml as _export

    _export(package, Path(out_path))


def load_craft(path: str | Path) -> dict[str, Any]:
    """Load a craft file with auto-detection between native JSON and JNO XML."""
    p = Path(path)
    if not p.is_file():
        raise PcwFormatError(f"craft file not found: {p}")
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig")
    stripped = text.lstrip()
    if p.suffix.lower() == ".xml" or stripped.startswith("<"):
        return compile_jno_xml(p)
    try:
        package = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PcwFormatError(f"{p}: invalid JSON: {exc}") from exc
    validate(package)
    return package


def inspect_package(package: dict[str, Any]) -> dict[str, Any]:
    """Return a compact JSON-serializable summary for CLI inspect."""
    summary = summarize_package(package)
    # Validate but still allow inspect to report warnings/errors in output.
    summary["validation_errors"] = validate_package(package)
    return summary