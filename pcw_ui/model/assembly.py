"""Editable assembly document (pure Python, no Qt, no protocol).

The document is the *edit-state* authority: placements are changed here, then serialized
to a scenario JSON consumed by a fresh ``pcw-headless serve`` session.  The engine session
never sees editor details (selection, gizmos, undo, ...); this separation keeps a future
VAB editor possible without touching the physics core.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .catalog import PartCatalog, PartDef, Vec3


@dataclass
class PartPlacement:
    def_id: str
    pos: Vec3 = Vec3()
    fill: float = 1.0
    parent: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "def": self.def_id,
            "pos": {"x": self.pos.x, "y": self.pos.y, "z": self.pos.z},
            "fill": self.fill,
            "parent": self.parent,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "PartPlacement":
        return cls(
            def_id=str(raw.get("def", "")),
            pos=Vec3.from_value(raw.get("pos")),
            fill=float(raw.get("fill", 1.0) if raw.get("fill") is not None else 1.0),
            parent=int(raw["parent"]) if raw.get("parent") is not None else None,
        )


@dataclass
class PlacedPart:
    """Resolved placement geometry for rendering / info cards."""

    index: int
    placement: PartPlacement
    part: PartDef
    wet_mass: float
    local_pos_body: Vec3  # relative to assembly centre of mass, body axes (+Z down)
    parent: Optional[int]
    attached_to: Optional[str]


class AssemblyDocument:
    """A scenario template plus the list of placed parts."""

    def __init__(
        self,
        scenario_template: Mapping[str, Any],
        placements: List[PartPlacement],
        entity_index: int = 0,
    ):
        self.template: Dict[str, Any] = copy.deepcopy(dict(scenario_template))
        self.placements: List[PartPlacement] = list(placements)
        self.entity_index = entity_index
        entities = self.template.get("entities") or []
        if not entities:
            raise ValueError("scenario has no entities")
        if entity_index < 0 or entity_index >= len(entities):
            raise ValueError(f"entity_index {entity_index} out of range")

    # ------------------------------------------------------------------ load / save
    @classmethod
    def from_scenario_dict(
        cls, scenario: Mapping[str, Any], entity_index: int = 0
    ) -> "AssemblyDocument":
        entities = scenario.get("entities") or []
        if not entities:
            raise ValueError("scenario has no entities")
        entity = entities[entity_index]
        placements = [PartPlacement.from_dict(p) for p in (entity.get("parts") or [])]
        return cls(scenario, placements, entity_index)

    @classmethod
    def from_scenario_file(cls, path: str | Path, entity_index: int = 0) -> "AssemblyDocument":
        text = Path(path).read_text(encoding="utf-8")
        return cls.from_scenario_dict(json.loads(text), entity_index)

    @property
    def scenario_name(self) -> str:
        return str(self.template.get("name", "scenario"))

    @property
    def entity_dict(self) -> Dict[str, Any]:
        return self.template["entities"][self.entity_index]

    @property
    def dt_core(self) -> float:
        return float(self.template.get("dt_core", 0.05))

    def to_scenario_dict(self) -> Dict[str, Any]:
        out = copy.deepcopy(self.template)
        out["entities"][self.entity_index]["parts"] = [p.to_dict() for p in self.placements]
        # Interactive flights are human-driven; never embed scripted commands.
        out["entities"][self.entity_index]["throttle"] = float(
            out["entities"][self.entity_index].get("throttle", 0.0) or 0.0
        )
        if "commands" not in out:
            out["commands"] = []
        return out

    def to_scenario_json(self) -> str:
        return json.dumps(self.to_scenario_dict(), ensure_ascii=False, indent=2)

    def save_scenario(self, path: str | Path) -> Path:
        path = Path(path)
        path.write_text(self.to_scenario_json() + "\n", encoding="utf-8")
        return path

    # ------------------------------------------------------------------ geometry
    def resolve(self, catalog: PartCatalog) -> List[PlacedPart]:
        """Compute wet masses and COM-relative part centres using catalog facts.

        Mirrors the core builder's mass aggregation (dry mass + fill * capacity * density)
        for visual placement only; authoritative mass during flight comes from the engine.
        """
        resolved: List[PlacedPart] = []
        total_mass = 0.0
        weighted = Vec3()
        for idx, pl in enumerate(self.placements):
            part = catalog.get(pl.def_id)
            wet = part.wet_mass(pl.fill)
            total_mass += wet
            weighted = weighted + (pl.pos * wet)
            resolved.append(
                PlacedPart(
                    index=idx,
                    placement=pl,
                    part=part,
                    wet_mass=wet,
                    local_pos_body=Vec3(),
                    parent=pl.parent,
                    attached_to=None,
                )
            )
        com = (weighted * (1.0 / total_mass)) if total_mass > 0.0 else Vec3()
        for rp in resolved:
            rp.local_pos_body = rp.placement.pos - com
            if rp.parent is not None and 0 <= rp.parent < len(resolved):
                rp.attached_to = resolved[rp.parent].part.name
        self._com_local = com
        self._total_wet_mass = total_mass
        return resolved

    def com_local(self, catalog: PartCatalog) -> Vec3:
        self.resolve(catalog)
        return self._com_local

    def total_wet_mass(self, catalog: PartCatalog) -> float:
        self.resolve(catalog)
        return self._total_wet_mass