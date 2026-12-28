"""Best-effort JNO XML exporter for native ``pcw.craft/1`` packages.

Lossless round-trip is guaranteed only for unmodified imports: the adapter stores the original
XML pass-through blob and a structural fingerprint in ``craft.source_meta``. If the native craft
was edited, export refuses with :class:`PcwFormatError` rather than silently dropping unknown JNO
configuration. Native-origin packages cannot be exported to JNO XML.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..schema import PcwFormatError, load_package, validate_package
from .compiler import _craft_fingerprint


def _guard_target(out_path: Path) -> None:
    resolved = out_path.resolve()
    if any(part.lower() == "craftdesigns" for part in resolved.parts):
        raise PcwFormatError(
            f"refusing to write into the JNO user CraftDesigns directory: {resolved}. "
            "Export to a repository/temp path instead."
        )


def export_jno_xml(package: dict[str, Any] | str | Path, out_path: str | Path) -> None:
    if isinstance(package, (str, Path)):
        pkg = load_package(package)
    else:
        pkg = package
    errors = validate_package(pkg)
    if errors:
        raise PcwFormatError("invalid pcw.craft/1 package: " + "; ".join(errors))
    out = Path(out_path)
    _guard_target(out)
    craft = pkg["craft"]
    source = craft.get("source") or {}
    meta = craft.get("source_meta") or {}
    raw_xml = meta.get("raw_xml")
    stored_fp = meta.get("import_fingerprint")
    if source.get("kind") != "jno-xml":
        raise PcwFormatError(
            "export_jno_xml only supports packages imported from JNO XML (source.kind == 'jno-xml'); "
            f"this package has source.kind={source.get('kind')!r}"
        )
    if not isinstance(raw_xml, str) or not raw_xml:
        raise PcwFormatError(
            "export_jno_xml only supports packages imported from JNO XML and left unmodified; "
            "this package has no source_meta.raw_xml pass-through blob"
        )
    current_fp = _craft_fingerprint(craft)
    if stored_fp != current_fp:
        raise PcwFormatError(
            "export_jno_xml refused: the native craft was modified after import and cannot be mapped "
            "back to JNO XML without risking silent data loss. Re-import the original XML or edit in JNO."
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    # raw_xml is canonical LF (parser normalizes line endings for cross-platform determinism).
    out.write_bytes(raw_xml.encode("utf-8"))
    # Keep a small diagnostic trail in-memory for callers that inspect warnings.
    meta.setdefault("export_warnings", [])
    if "lossless_roundtrip: original XML emitted unmodified" not in meta["export_warnings"]:
        meta["export_warnings"].append("lossless_roundtrip: original XML emitted unmodified")