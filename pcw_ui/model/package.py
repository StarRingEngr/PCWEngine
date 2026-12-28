"""Native ``pcw.craft/1`` package loading and UI-facing craft documents.

Pure Python (no Qt, no protocol, no physics).  This module is the only door through which
the UI learns *what a vehicle is*:

* ``CraftPackage.from_file(path)`` accepts a native ``*.pcwcraft.json`` package, a legacy
  scenario JSON (wrapped by an adapter once the part catalog is known) or an external
  ``*.xml`` file (delegated read-only to ``tools/pcwformats.load_craft``; UI never parses
  XML itself).
* ``CraftDocument`` is the single render/HUD input.  It has no knowledge of whether the
  vehicle came from a native package, an external bridge or a legacy scenario: every part
  is addressed by its instance ``uid`` (== ``scenario.entities[0].parts`` index).
"""

from __future__ import annotations

import copy
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .catalog import PartCatalog, PartDef, Vec3

NATIVE_FORMAT = "pcw.craft/1"
ROLES = ("command", "tank", "engine", "parachute", "crew", "structure", "unknown")
_STRUCTURE_DEFS = {"decoupler", "truss", "probe_core", "battery"}
_DEF_ROLE = {
    "capsule_mk2": "command",
    "capsule_mk1": "command",
    "probe_core": "command",
    "fuel_tank_medium": "tank",
    "fuel_tank_small": "tank",
    "fuel_tank_large": "tank",
    "engine_chem_m2": "engine",
    "engine_chem_m": "engine",
    "engine_chem_l": "engine",
    "engine_electric": "engine",
    "engine_ntp": "engine",
    "engine_zpinch": "engine",
    "engine_ffre": "engine",
    "parachute_canister": "parachute",
    "crew_member": "crew",
}
_CATEGORY_ROLE = {
    "command": "command",
    "fuel": "tank",
    "engine": "engine",
    "parachute": "parachute",
    "crew": "crew",
    "structure": "structure",
    "power": "structure",
}


class PackageError(ValueError):
    """User-presentable (Chinese) error raised for any unreadable package."""


# ---------------------------------------------------------------------- small helpers
def _f(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(default)
    return v if math.isfinite(v) else float(default)


def _vec3(value: Any, default: Optional[Vec3] = None) -> Vec3:
    base = default if default is not None else Vec3()
    if isinstance(value, Vec3):
        return value
    if isinstance(value, Mapping):
        return Vec3(_f(value.get("x"), base.x), _f(value.get("y"), base.y), _f(value.get("z"), base.z))
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return Vec3(_f(value[0], base.x), _f(value[1], base.y), _f(value[2], base.z))
    return base


def _quat(value: Any) -> Tuple[float, float, float, float]:
    """Normalise ``[w, x, y, z]`` (also tolerant of dict form); identity on garbage."""
    w, x, y, z = 1.0, 0.0, 0.0, 0.0
    if isinstance(value, Mapping):
        w, x, y, z = _f(value.get("w"), 1.0), _f(value.get("x")), _f(value.get("y")), _f(value.get("z"))
    elif isinstance(value, (list, tuple)) and len(value) >= 4:
        w, x, y, z = _f(value[0], 1.0), _f(value[1]), _f(value[2]), _f(value[3])
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n <= 1e-12:
        return (1.0, 0.0, 0.0, 0.0)
    return (w / n, x / n, y / n, z / n)


def derive_role(def_id: str, category: str = "", role_hint: Optional[str] = None) -> str:
    if role_hint and role_hint in ROLES and role_hint != "unknown":
        return role_hint
    if def_id in _DEF_ROLE:
        return _DEF_ROLE[def_id]
    if category in _CATEGORY_ROLE:
        return _CATEGORY_ROLE[category]
    if def_id in _STRUCTURE_DEFS:
        return "structure"
    return "unknown"


def _source_labels(kind: str, adapter: str = "", file_name: str = "", meta: Optional[Mapping[str, Any]] = None) -> Tuple[str, str]:
    """Return (short_chip_label, long_source_line) for display only."""
    k = (kind or "").lower()
    a = (adapter or "").lower()
    meta = meta or {}
    if k == "native":
        return ("原生载具", "来源：原生载具包 · pcw.craft/1")
    if k == "scenario":
        scen = str(meta.get("scenario_name") or file_name or "")
        return ("兼容场景", f"来源：兼容场景 · {scen}" if scen else "来源：兼容场景")
    if "jno" in k or "jno" in a:
        return ("外部导入 · 临时桥接", "来源：外部导入 · JNO XML（临时桥接）")
    if not k:
        return ("原生载具", "来源：PCWEngine 载具包")
    return (f"外部载具 · {kind}", f"来源：{kind}{(' · ' + adapter) if adapter else ''}")


# ---------------------------------------------------------------------- craft document
@dataclass(frozen=True)
class CraftPart:
    """One part instance.  ``uid`` is the identity used by every UI layer."""

    uid: int
    def_id: str
    name: str
    category: str
    role: str
    stage: int
    pos: Vec3  # visual bounding-box centre in the craft body frame (same frame as com)
    rot: Tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)  # (w, x, y, z) body frame
    size: Vec3 = field(default_factory=Vec3)  # dx, dy, dz (dz = axial length)
    fill: float = 1.0
    render: bool = True
    crew: int = 0
    parent: Optional[int] = None
    source_ref: Mapping[str, Any] = field(default_factory=dict)
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class CraftDocument:
    name: str
    label: str
    format: str
    source_kind: str
    source_label: str
    source_line: str
    source_meta: Mapping[str, Any]
    entity_id: int
    axes: str
    units: str
    com: Vec3
    bounds_min: Vec3
    bounds_max: Vec3
    contact_radius: float
    parts: List[CraftPart]
    stages: List[Dict[str, Any]]
    warnings: List[str]
    scenario: Dict[str, Any]
    path: Optional[str] = None

    # ------------------------------------------------------------------ convenience
    @property
    def dt_core(self) -> float:
        return _f(self.scenario.get("dt_core"), 0.05) or 0.05

    @property
    def rendered_parts(self) -> List[CraftPart]:
        return [p for p in self.parts if p.render]

    def part_by_uid(self, uid: int) -> Optional[CraftPart]:
        for p in self.parts:
            if p.uid == uid:
                return p
        return None

    def index_of_uid(self, uid: int) -> Optional[int]:
        for i, p in enumerate(self.parts):
            if p.uid == uid:
                return i
        return None

    @property
    def uids_contiguous(self) -> bool:
        return sorted(p.uid for p in self.parts) == list(range(len(self.parts)))

    def to_scenario_dict(self) -> Dict[str, Any]:
        out = copy.deepcopy(self.scenario)
        # Interactive flights are human-driven; never replay embedded scripted commands.
        out["commands"] = []
        return out

    def to_scenario_json(self) -> str:
        return json.dumps(self.to_scenario_dict(), ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------- package
@dataclass
class CraftPackage:
    """A validated container: either a native ``pcw.craft/1`` package or a legacy scenario."""

    format: str
    craft: Optional[Dict[str, Any]]
    scenario: Dict[str, Any]
    path: Optional[str] = None
    origin: str = "native"  # "native" | "scenario" | "external"

    # ------------------------------------------------------------------ constructors
    @classmethod
    def from_dict(cls, pkg: Mapping[str, Any], path: Optional[str | Path] = None) -> "CraftPackage":
        if not isinstance(pkg, Mapping):
            raise PackageError("载具包必须是 JSON 对象")
        fmt = str(pkg.get("format") or "")
        if fmt != NATIVE_FORMAT:
            raise PackageError(f"不支持的载具包格式：{fmt or '（缺少 format 字段）'}，需要 {NATIVE_FORMAT}")
        craft = pkg.get("craft")
        scenario = pkg.get("scenario")
        if not isinstance(craft, Mapping):
            raise PackageError("载具包缺少 craft 清单")
        if not isinstance(scenario, Mapping):
            raise PackageError("载具包缺少可运行的 scenario 场景数据")
        if not isinstance(scenario.get("entities"), list) or not scenario.get("entities"):
            raise PackageError("载具包的 scenario 中没有实体，无法启动仿真")
        craft_d = copy.deepcopy(dict(craft))
        # Keep warnings/scenario strings as-is; convert only what we index.
        return cls(
            format=NATIVE_FORMAT,
            craft=craft_d,
            scenario=copy.deepcopy(dict(scenario)),
            path=str(path) if path is not None else None,
            origin="native",
        )

    @classmethod
    def from_scenario_dict(cls, scenario: Mapping[str, Any], path: Optional[str | Path] = None) -> "CraftPackage":
        if not isinstance(scenario, Mapping) or not isinstance(scenario.get("entities"), list) or not scenario.get("entities"):
            raise PackageError("场景文件缺少 entities，无法加载")
        return cls(
            format="scenario",
            craft=None,
            scenario=copy.deepcopy(dict(scenario)),
            path=str(path) if path is not None else None,
            origin="scenario",
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "CraftPackage":
        p = Path(path)
        if not p.exists():
            raise PackageError(f"文件不存在：{p}")
        if p.is_dir():
            raise PackageError("请选择载具包文件（.pcwcraft.json）而不是文件夹")
        suffix = p.suffix.lower()
        if suffix == ".xml":
            return cls._from_external_xml(p)
        try:
            text = p.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise PackageError(f"无法读取文件：{exc}") from exc
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise PackageError(f"文件不是有效的 JSON：第 {exc.lineno} 行附近有语法错误") from exc
        if not isinstance(data, dict):
            raise PackageError("文件内容不是 JSON 对象，无法识别为载具包或场景")
        fmt = data.get("format")
        if fmt == NATIVE_FORMAT:
            return cls.from_dict(data, p)
        if fmt:
            raise PackageError(f"不支持的载具包格式：{fmt}（当前仅支持 {NATIVE_FORMAT}）")
        if "craft" in data and "scenario" in data:
            raise PackageError("载具包缺少 format 字段（应为 pcw.craft/1）")
        if isinstance(data.get("entities"), list):
            return cls.from_scenario_dict(data, p)
        raise PackageError("无法识别的文件：既不是 pcw.craft/1 原生载具包，也不是 PCW 场景 JSON")

    @classmethod
    def _from_external_xml(cls, p: Path) -> "CraftPackage":
        loader, err_cls = _load_pcwformats()
        try:
            pkg = loader(str(p))
        except Exception as exc:  # PcwFormatError or adapter failures
            name = err_cls.__name__ if err_cls is not None else type(exc).__name__
            if err_cls is not None and isinstance(exc, err_cls):
                raise PackageError(f"外部存档解析失败：{exc}") from exc
            raise PackageError(f"外部存档导入失败（{name}）：{exc}") from exc
        package = cls.from_dict(pkg, p)
        package.origin = "external"
        return package

    # ------------------------------------------------------------------ document
    def to_document(self, catalog: Optional[PartCatalog] = None, entity_id: int = 1) -> CraftDocument:
        if self.craft is not None:
            return self._native_document(self.craft, self.scenario, catalog, entity_id)
        return self._legacy_document(self.scenario, catalog, entity_id)

    # ------------------------------------------------------------------ native manifest
    def _native_document(
        self,
        craft: Mapping[str, Any],
        scenario: Mapping[str, Any],
        catalog: Optional[PartCatalog],
        entity_id: int,
    ) -> CraftDocument:
        raw_parts = craft.get("parts") or []
        if not isinstance(raw_parts, list):
            raise PackageError("载具清单 parts 字段格式错误")
        parts: List[CraftPart] = []
        seen: set[int] = set()
        for idx, raw in enumerate(raw_parts):
            if not isinstance(raw, Mapping):
                continue
            def_id = str(raw.get("def") or "")
            uid = int(_f(raw.get("uid"), idx))
            if uid in seen:
                uid = max(seen) + 1
            seen.add(uid)
            cat_part = catalog.get(def_id) if catalog is not None else None
            size = _vec3(raw.get("size"), None)
            if size.as_tuple() == (0.0, 0.0, 0.0) and cat_part is not None:
                size = cat_part.size
            role = derive_role(def_id, str(raw.get("category") or ""), str(raw.get("role") or "") or None)
            render_flag = raw.get("render", True)
            render = bool(render_flag) if render_flag is not None else True
            if role == "crew" and "render" not in raw:
                render = False
            known = set(raw.keys())
            extra = {k: v for k, v in raw.items() if k not in _KNOWN_PART_KEYS}
            parts.append(
                CraftPart(
                    uid=uid,
                    def_id=def_id,
                    name=str(raw.get("name") or (cat_part.name if cat_part is not None else def_id)),
                    category=str(raw.get("category") or (cat_part.category if cat_part is not None else "")),
                    role=role,
                    stage=int(_f(raw.get("stage"), 0)),
                    pos=_vec3(raw.get("pos"), Vec3()),
                    rot=_quat(raw.get("rot")),
                    size=size,
                    fill=max(0.0, min(1.0, _f(raw.get("fill"), 1.0) if raw.get("fill") is not None else 1.0)),
                    render=render,
                    crew=int(_f(raw.get("crew"), 0)),
                    parent=int(raw["parent"]) if raw.get("parent") is not None else None,
                    source_ref=dict(raw.get("source_ref") or {}) if isinstance(raw.get("source_ref"), Mapping) else {},
                    extra=extra,
                )
            )
        if not parts:
            raise PackageError("载具清单中没有任何零件")

        com = _vec3(craft.get("com"), Vec3())
        has_bounds = craft.get("bounds_min") is not None and craft.get("bounds_max") is not None
        if has_bounds:
            bmin, bmax = _vec3(craft.get("bounds_min")), _vec3(craft.get("bounds_max"))
        else:
            bmin = Vec3(
                min(p.pos.x - p.size.x * 0.5 for p in parts),
                min(p.pos.y - p.size.y * 0.5 for p in parts),
                min(p.pos.z - p.size.z * 0.5 for p in parts),
            )
            bmax = Vec3(
                max(p.pos.x + p.size.x * 0.5 for p in parts),
                max(p.pos.y + p.size.y * 0.5 for p in parts),
                max(p.pos.z + p.size.z * 0.5 for p in parts),
            )
        source = craft.get("source") if isinstance(craft.get("source"), Mapping) else {}
        adapter = str(source.get("adapter") or "")
        file_name = str(source.get("file") or (Path(self.path).name if self.path else ""))
        if self.origin == "external":
            # Everything entering through the external read-only bridge is labelled as such,
            # regardless of the provenance recorded in the file itself.
            kind = "jno-xml"
        else:
            kind = "native"
        chip, line = _source_labels(kind, adapter, file_name, {})
        warnings_raw = craft.get("warnings") or []
        warnings = [str(w) for w in warnings_raw] if isinstance(warnings_raw, list) else []
        stages = [dict(s) for s in (craft.get("stages") or []) if isinstance(s, Mapping)]
        name = str(craft.get("name") or craft.get("label") or (Path(self.path).stem if self.path else "未命名载具"))
        label = str(craft.get("label") or name)
        return CraftDocument(
            name=name,
            label=label,
            format=NATIVE_FORMAT,
            source_kind=kind,
            source_label=chip,
            source_line=line,
            source_meta=dict(craft.get("source_meta") or {}) if isinstance(craft.get("source_meta"), Mapping) else {},
            entity_id=int(entity_id),
            axes=str(craft.get("axes") or "pcw_body_z_down"),
            units=str(craft.get("units") or "m,kg,s"),
            com=com,
            bounds_min=bmin,
            bounds_max=bmax,
            contact_radius=_f(craft.get("contact_radius_m"), 0.0),
            parts=parts,
            stages=stages,
            warnings=warnings,
            scenario=copy.deepcopy(dict(scenario)),
            path=self.path,
        )

    # ------------------------------------------------------------------ legacy scenario adapter
    def _legacy_document(
        self,
        scenario: Mapping[str, Any],
        catalog: Optional[PartCatalog],
        entity_id: int,
    ) -> CraftDocument:
        entities = scenario.get("entities") or []
        if not entities:
            raise PackageError("场景缺少实体")
        entity = entities[0]
        placements = entity.get("parts") or []
        parts: List[CraftPart] = []
        warnings: List[str] = []
        weighted = Vec3()
        total = 0.0
        for idx, pl in enumerate(placements):
            if not isinstance(pl, Mapping):
                continue
            def_id = str(pl.get("def") or "")
            part: PartDef = catalog.get(def_id) if catalog is not None else PartDef(id=def_id, name=def_id, category="unknown", dry_mass=0.0, size=Vec3(1, 1, 1))
            if catalog is not None and def_id not in catalog:
                warnings.append(f"未知零件类型 “{def_id}”：已在 #{idx} 使用通用外观")
            fill = _f(pl.get("fill"), 1.0) if pl.get("fill") is not None else 1.0
            fill = max(0.0, min(1.0, fill))
            wet = part.wet_mass(fill)
            pos = _vec3(pl.get("pos"), Vec3())
            total += wet
            weighted = weighted + (pos * wet)
            role = derive_role(def_id, part.category)
            render = role != "crew" and def_id != "crew_member"
            parts.append(
                CraftPart(
                    uid=idx,
                    def_id=def_id,
                    name=part.name or def_id,
                    category=part.category,
                    role=role,
                    stage=0,
                    pos=pos,
                    rot=(1.0, 0.0, 0.0, 0.0),
                    size=part.size,
                    fill=fill,
                    render=render,
                    crew=1 if role == "crew" else 0,
                    parent=int(pl["parent"]) if pl.get("parent") is not None else None,
                    source_ref={"index": idx},
                )
            )
        if not parts:
            raise PackageError("场景实体中没有任何零件")
        com = (weighted * (1.0 / total)) if total > 0.0 else Vec3()
        bmin = Vec3(
            min(p.pos.x - p.size.x * 0.5 for p in parts),
            min(p.pos.y - p.size.y * 0.5 for p in parts),
            min(p.pos.z - p.size.z * 0.5 for p in parts),
        )
        bmax = Vec3(
            max(p.pos.x + p.size.x * 0.5 for p in parts),
            max(p.pos.y + p.size.y * 0.5 for p in parts),
            max(p.pos.z + p.size.z * 0.5 for p in parts),
        )
        tags = entity.get("tags") if isinstance(entity.get("tags"), Mapping) else {}
        contact_radius = _f(tags.get("contact_radius"), 0.0) if tags else 0.0
        name = str(scenario.get("name") or (Path(self.path).stem if self.path else "场景载具"))
        chip, line = _source_labels("scenario", file_name=(Path(self.path).name if self.path else ""), meta={"scenario_name": name})
        return CraftDocument(
            name=name,
            label=name,
            format="scenario",
            source_kind="scenario",
            source_label=chip,
            source_line=line,
            source_meta={},
            entity_id=int(entity_id),
            axes="pcw_body_z_down",
            units="m,kg,s",
            com=com,
            bounds_min=bmin,
            bounds_max=bmax,
            contact_radius=contact_radius,
            parts=parts,
            stages=[],
            warnings=warnings,
            scenario=copy.deepcopy(dict(scenario)),
            path=self.path,
        )


_KNOWN_PART_KEYS = {
    "uid", "def", "name", "category", "role", "stage", "pos", "rot", "size",
    "fill", "render", "crew", "parent", "source_ref",
}


# ---------------------------------------------------------------------- external bridge
_PCWFORMATS: Optional[Tuple[Any, Any]] = None


def _load_pcwformats() -> Tuple[Any, Any]:
    """Import ``tools/pcwformats`` lazily (repo root ``tools`` on sys.path)."""
    global _PCWFORMATS
    if _PCWFORMATS is not None:
        return _PCWFORMATS
    repo = Path(__file__).resolve().parents[2]
    tools_dir = repo / "tools"
    if tools_dir.is_dir() and str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    try:
        import pcwformats  # type: ignore
    except Exception as exc:  # ImportError or broken module
        raise PackageError(
            "外部桥接模块尚未就绪（tools/pcwformats 不可用）。"
            "原生 pcw.craft/1 载具包仍可直接打开；外部存档导入暂不可用。"
        ) from exc
    load_fn = getattr(pcwformats, "load_craft", None)
    if not callable(load_fn):
        raise PackageError("外部桥接模块缺少 load_craft 接口，无法导入外部存档")
    err_cls = getattr(pcwformats, "PcwFormatError", None)
    _PCWFORMATS = (load_fn, err_cls)
    return _PCWFORMATS


def pcwformats_status() -> Dict[str, Any]:
    """Read-only probe used by the UI to label the external bridge entry."""
    try:
        load_fn, _ = _load_pcwformats()
        return {"available": True, "has_load_craft": callable(load_fn)}
    except PackageError as exc:
        return {"available": False, "reason": str(exc)}


def default_package_path(repo_root: str | Path) -> Tuple[Path, bool]:
    """Return (path, is_native_fixture): native fixture if present, else legacy scenario."""
    root = Path(repo_root)
    native = root / "fixtures" / "crafts" / "new.pcwcraft.json"
    if native.is_file():
        return native, True
    return root / "scenarios" / "rocket_first_flight.json", False