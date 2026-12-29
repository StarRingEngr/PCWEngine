"""Built-in part catalog model (read-only facts supplied by the Rust core).

The UI never defines part physics.  Every mass / size / resource / engine value shown by
the HUD or used to size a procedural mesh comes from ``Query::PartCatalog`` returned by
``pcw-headless serve``.  This module only parses and indexes that payload.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional


@dataclass(frozen=True)
class Vec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    @classmethod
    def from_value(cls, value: Any, default: "Vec3" = None) -> "Vec3":
        if isinstance(value, Vec3):
            return value
        if isinstance(value, Mapping):
            return cls(
                float(value.get("x", 0.0) or 0.0),
                float(value.get("y", 0.0) or 0.0),
                float(value.get("z", 0.0) or 0.0),
            )
        if isinstance(value, (list, tuple)) and len(value) >= 3:
            return cls(float(value[0]), float(value[1]), float(value[2]))
        return default if default is not None else cls()

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def __add__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x - other.x, self.y - other.y, self.z - other.z)

    def __mul__(self, scalar: float) -> "Vec3":
        return Vec3(self.x * scalar, self.y * scalar, self.z * scalar)

    __rmul__ = __mul__


@dataclass(frozen=True)
class ResourceDef:
    capacity: float = 0.0
    density: float = 0.0
    fill: float = 1.0

    @classmethod
    def from_core(cls, value: Mapping[str, Any]) -> "ResourceDef":
        return cls(
            capacity=float(value.get("capacity", 0.0) or 0.0),
            density=float(value.get("density", 0.0) or 0.0),
            fill=float(value.get("fill", 1.0) if value.get("fill") is not None else 1.0),
        )


@dataclass(frozen=True)
class EngineSpec:
    kind: str = ""
    name: str = ""
    thrust_vac: float = 0.0
    isp_vac: float = 0.0
    propellant: str = "propellant"
    power_draw_w: float = 0.0
    power_resource: str = "power"
    thrust_dir_body: Vec3 = field(default_factory=Vec3)
    metadata: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_core(cls, value: Optional[Mapping[str, Any]]) -> Optional["EngineSpec"]:
        if not value:
            return None
        return cls(
            kind=str(value.get("kind", "")),
            name=str(value.get("name", "")),
            thrust_vac=float(value.get("thrust_vac", 0.0) or 0.0),
            isp_vac=float(value.get("isp_vac", 0.0) or 0.0),
            propellant=str(value.get("propellant", "propellant")),
            power_draw_w=float(value.get("power_draw_w", 0.0) or 0.0),
            power_resource=str(value.get("power_resource", "power")),
            thrust_dir_body=Vec3.from_value(value.get("thrust_dir_body"), Vec3(1.0, 0.0, 0.0)),
            metadata=dict(value.get("metadata") or {}),
        )


@dataclass(frozen=True)
class PartDef:
    id: str
    name: str
    category: str
    dry_mass: float
    size: Vec3
    resources: Mapping[str, ResourceDef] = field(default_factory=dict)
    engine: Optional[EngineSpec] = None
    break_force: float = 0.0
    stiffness: float = 0.0
    metadata: Mapping[str, str] = field(default_factory=dict)
    property_schema: Tuple[Mapping[str, Any], ...] = ()
    nozzle_exit_radius_m: float = 0.0

    @classmethod
    def from_core(cls, value: Mapping[str, Any]) -> "PartDef":
        resources = {
            str(k): ResourceDef.from_core(v)
            for k, v in (value.get("resources") or {}).items()
        }
        schema = value.get("property_schema") or []
        if not isinstance(schema, (list, tuple)):
            schema = []
        nozzle_exit = value.get("nozzle_exit_radius_m")
        if nozzle_exit is None and isinstance(value.get("engine"), Mapping):
            nozzle_exit = value["engine"].get("nozzle_exit_radius_m")
        return cls(
            id=str(value.get("id") or value.get("def") or ""),
            name=str(value.get("name", "")),
            category=str(value.get("category", "")),
            dry_mass=float(value.get("dry_mass", 0.0) or 0.0),
            size=Vec3.from_value(value.get("size"), Vec3(1.0, 1.0, 1.0)),
            resources=resources,
            engine=EngineSpec.from_core(value.get("engine")),
            break_force=float(value.get("break_force", 0.0) or 0.0),
            stiffness=float(value.get("stiffness", 0.0) or 0.0),
            metadata=dict(value.get("metadata") or {}),
            property_schema=tuple(dict(f) for f in schema if isinstance(f, Mapping)),
            nozzle_exit_radius_m=float(nozzle_exit or 0.0) if nozzle_exit is not None else 0.0,
        )

    def resource_mass(self, fill: float = 1.0, resource: Optional[str] = None) -> float:
        total = 0.0
        for key, rd in self.resources.items():
            if resource is not None and key != resource:
                continue
            total += rd.capacity * max(0.0, min(1.0, float(fill))) * rd.density
        return total

    def wet_mass(self, fill: float = 1.0) -> float:
        return self.dry_mass + self.resource_mass(fill)

    def propellant_capacity(self) -> float:
        rd = self.resources.get("propellant")
        return rd.capacity if rd is not None else 0.0


def _fallback_def(def_id: str) -> PartDef:
    """Generic geometry fallback for an unknown def (renderer must never crash)."""
    return PartDef(
        id=def_id,
        name=def_id,
        category="unknown",
        dry_mass=0.0,
        size=Vec3(1.0, 1.0, 1.0),
        resources={},
        engine=None,
        break_force=0.0,
        stiffness=0.0,
        metadata={},
    )


class PartCatalog:
    """Index over ``PartDef`` objects keyed by id, sourced from the Rust core."""

    def __init__(self, parts: Iterable[PartDef]):
        self._parts: Dict[str, PartDef] = {p.id: p for p in parts}

    @classmethod
    def from_query_result(cls, result: Mapping[str, Any]) -> "PartCatalog":
        raw_parts = result.get("parts", [])
        if isinstance(raw_parts, Mapping):
            raw_parts = list(raw_parts.values())
        return cls(PartDef.from_core(p) for p in raw_parts)

    def __len__(self) -> int:
        return len(self._parts)

    def __contains__(self, def_id: str) -> bool:
        return def_id in self._parts

    def __iter__(self) -> Iterator[PartDef]:
        return iter(self._parts.values())

    def ids(self) -> List[str]:
        return sorted(self._parts.keys())

    def get(self, def_id: str) -> PartDef:
        """Return the catalog entry, or a generic fallback for unknown defs."""
        part = self._parts.get(def_id)
        if part is None:
            return _fallback_def(def_id)
        return part

    def require(self, def_id: str) -> PartDef:
        if def_id not in self._parts:
            raise KeyError(f"unknown part def '{def_id}'")
        return self._parts[def_id]