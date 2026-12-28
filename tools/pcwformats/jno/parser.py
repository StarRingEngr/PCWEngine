"""JNO XML parser: external-craft XML -> raw document model.

The parser is intentionally tolerant: malformed numeric fields become defaults plus a warning
entry, while the full original XML text and unknown attributes/child elements are preserved for
diagnostics and lossless round-trip of unmodified imports. Nothing here is imported by
``pcw-core`` or ``pcwformats.schema``; this is strictly part of the temporary import bridge.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..schema import PcwFormatError


class JnoParseError(PcwFormatError):
    """Raised when a file cannot be parsed as JNO craft XML at all."""


def _parse_float(text: str | None, default: float, warnings: list[str], label: str) -> float:
    if text is None or str(text).strip() == "":
        return default
    try:
        value = float(text)
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError
        return value
    except (TypeError, ValueError):
        warnings.append(f"invalid_number: {label}={text!r}; using {default}")
        return default


def _parse_vec3(text: str | None, default: tuple[float, float, float], warnings: list[str], label: str) -> tuple[float, float, float]:
    if text is None or str(text).strip() == "":
        return default
    parts = [p.strip() for p in str(text).split(",")]
    if len(parts) != 3:
        warnings.append(f"invalid_vector: {label}={text!r}; using {default}")
        return default
    try:
        vals = tuple(float(p) for p in parts)
        if any(v != v or v in (float("inf"), float("-inf")) for v in vals):
            raise ValueError
        return vals  # type: ignore[return-value]
    except ValueError:
        warnings.append(f"invalid_vector: {label}={text!r}; using {default}")
        return default


def _parse_int(text: str | None, default: int | None, warnings: list[str], label: str) -> int | None:
    if text is None or str(text).strip() == "":
        return default
    try:
        return int(float(str(text).strip()))
    except (TypeError, ValueError):
        warnings.append(f"invalid_int: {label}={text!r}; using {default}")
        return default


@dataclass
class RawPart:
    id: int
    part_type: str
    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    root: bool
    attrs: dict[str, str]
    children: dict[str, dict[str, str]]
    child_tags: list[str] = field(default_factory=list)
    raw_xml: str = ""


@dataclass
class RawConnection:
    part_a: int | None
    part_b: int | None
    attrs: dict[str, str]
    index: int = 0


@dataclass
class RawBody:
    id: int
    part_ids: list[int]
    mass: float | None
    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    center_of_mass: tuple[float, float, float]
    attrs: dict[str, str]


@dataclass
class JnoDocument:
    path: Path
    name: str
    xml_version: int | None
    root_attrs: dict[str, str]
    parts: list[RawPart]
    connections: list[RawConnection]
    bodies: list[RawBody]
    collisions: dict[str, str] | None
    raw_xml: str
    warnings: list[str] = field(default_factory=list)
    assembly_child_tags: list[str] = field(default_factory=list)
    top_level_tags: list[str] = field(default_factory=list)

    @property
    def file_name(self) -> str:
        return self.path.name


def parse_xml_text(text: str, path: str | Path = "<memory>", warnings: list[str] | None = None) -> JnoDocument:
    warns: list[str] = list(warnings or [])
    # Canonical LF line endings make raw_xml / fingerprints / export deterministic across
    # Windows CRLF and Unix LF checkouts (the repository uses ``* text=auto eol=lf``).
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise JnoParseError(f"{path}: XML parse error: {exc}") from exc
    if root.tag != "Craft":
        raise JnoParseError(f"{path}: root element must be <Craft>, got <{root.tag}>")
    root_attrs = dict(root.attrib)
    name = root_attrs.get("name", Path(str(path)).stem or "Unnamed")
    xml_version = _parse_int(root_attrs.get("xmlVersion"), None, warns, "Craft@xmlVersion")
    assembly = root.find("Assembly")
    if assembly is None:
        raise JnoParseError(f"{path}: missing <Assembly> element")

    parts: list[RawPart] = []
    parts_el = assembly.find("Parts")
    seen_ids: set[int] = set()
    part_elements = list(parts_el) if parts_el is not None else []
    for idx, pe in enumerate(part_elements):
        if pe.tag != "Part":
            warns.append(f"unknown_part_container_child: <{pe.tag}> ignored")
            continue
        pid = _parse_int(pe.attrib.get("id"), None, warns, f"Part[{idx}]@id")
        if pid is None:
            pid = -1 - idx
            warns.append(f"missing_part_id: part at index {idx} assigned synthetic id {pid}")
        if pid in seen_ids:
            warns.append(f"duplicate_part_id: id {pid} appears more than once; keeping both for diagnostics")
        seen_ids.add(pid)
        ptype = pe.attrib.get("partType") or "UnknownPart"
        if "partType" not in pe.attrib:
            warns.append(f"missing_part_type: part id {pid} has no partType")
        pos = _parse_vec3(pe.attrib.get("position"), (0.0, 0.0, 0.0), warns, f"Part {pid}@position")
        rot = _parse_vec3(pe.attrib.get("rotation"), (0.0, 0.0, 0.0), warns, f"Part {pid}@rotation")
        root_flag = pe.attrib.get("rootPart", "").strip().lower() in ("true", "1", "yes")
        children: dict[str, dict[str, str]] = {}
        child_tags: list[str] = []
        for ch in list(pe):
            child_tags.append(ch.tag)
            if ch.tag not in children:
                children[ch.tag] = dict(ch.attrib)
            else:
                # Preserve duplicate tag diagnostics; first occurrence remains primary.
                warns.append(f"duplicate_part_child_type: part {pid} has multiple <{ch.tag}> nodes; first kept")
        raw_part_xml = ET.tostring(pe, encoding="unicode")
        parts.append(
            RawPart(
                id=pid,
                part_type=ptype,
                position=pos,
                rotation=rot,
                root=root_flag,
                attrs=dict(pe.attrib),
                children=children,
                child_tags=child_tags,
                raw_xml=raw_part_xml,
            )
        )

    connections: list[RawConnection] = []
    conns_el = assembly.find("Connections")
    if conns_el is not None:
        ci = 0
        for ce in list(conns_el):
            if ce.tag != "Connection":
                continue
            a = _parse_int(ce.attrib.get("partA"), None, warns, f"Connection[{ci}]@partA")
            b = _parse_int(ce.attrib.get("partB"), None, warns, f"Connection[{ci}]@partB")
            connections.append(RawConnection(part_a=a, part_b=b, attrs=dict(ce.attrib), index=ci))
            ci += 1

    bodies: list[RawBody] = []
    bodies_el = assembly.find("Bodies")
    if bodies_el is not None:
        for bi, be in enumerate(list(bodies_el)):
            if be.tag != "Body":
                continue
            bid = _parse_int(be.attrib.get("id"), bi, warns, f"Body[{bi}]@id") or 0
            raw_ids = be.attrib.get("partIds", "")
            ids: list[int] = []
            if raw_ids.strip():
                for tok in raw_ids.split(","):
                    tok = tok.strip()
                    if not tok:
                        continue
                    try:
                        ids.append(int(float(tok)))
                    except ValueError:
                        warns.append(f"invalid_body_part_id: Body {bid} partIds token {tok!r} ignored")
            mass_txt = be.attrib.get("mass")
            mass = _parse_float(mass_txt, 0.0, warns, f"Body {bid}@mass") if mass_txt is not None else None
            bodies.append(
                RawBody(
                    id=bid,
                    part_ids=ids,
                    mass=mass,
                    position=_parse_vec3(be.attrib.get("position"), (0.0, 0.0, 0.0), warns, f"Body {bid}@position"),
                    rotation=_parse_vec3(be.attrib.get("rotation"), (0.0, 0.0, 0.0), warns, f"Body {bid}@rotation"),
                    center_of_mass=_parse_vec3(be.attrib.get("centerOfMass"), (0.0, 0.0, 0.0), warns, f"Body {bid}@centerOfMass"),
                    attrs=dict(be.attrib),
                )
            )

    collisions_el = assembly.find("Collisions")
    collisions = dict(collisions_el.attrib) if collisions_el is not None else None
    assembly_child_tags = [c.tag for c in list(assembly)]
    top_level_tags = [c.tag for c in list(root)]
    if not parts:
        warns.append("empty_parts: craft has no Part elements")
    return JnoDocument(
        path=Path(path),
        name=name,
        xml_version=xml_version,
        root_attrs=root_attrs,
        parts=parts,
        connections=connections,
        bodies=bodies,
        collisions=collisions,
        raw_xml=text,
        warnings=warns,
        assembly_child_tags=assembly_child_tags,
        top_level_tags=top_level_tags,
    )


def parse_file(path: str | Path) -> JnoDocument:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise JnoParseError(f"cannot read '{p}': {exc}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    return parse_xml_text(text, p)


def raw_part_children_summary(part: RawPart) -> dict[str, Any]:
    """Diagnostic helper used by reports/tests (not part of the native package)."""
    return {"part_type": part.part_type, "children": sorted(part.children.keys())}