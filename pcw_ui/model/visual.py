"""Visual style mapping, deliberately independent from the Rust physics catalog.

Core PartDef tells us *what the part is* (size, mass, engine).  This module decides
*how to draw it*: shape family, colours and a Chinese label.  Unknown defs or categories
fall back to a generic box so new parts never require renderer code changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from .catalog import PartDef


@dataclass(frozen=True)
class VisualStyle:
    shape: str          # "capsule" | "cylinder" | "engine" | "box"
    primary: str        # main colour, #rrggbb
    accent: str        # nose cone / band / bell colour
    secondary: str = "#202830"
    metallic: float = 0.2
    roughness: float = 0.45
    label_zh: str = "零件"
    emissive: str = "#000000"


BY_DEF: Dict[str, VisualStyle] = {
    "capsule_mk1": VisualStyle(
        shape="capsule", primary="#e6ecf4", accent="#c65a2e", secondary="#26303c",
        metallic=0.25, roughness=0.4, label_zh="控制舱",
    ),
    "capsule_mk2": VisualStyle(
        shape="capsule", primary="#eef2f8", accent="#2f8fbf", secondary="#26303c",
        metallic=0.25, roughness=0.4, label_zh="控制舱 Mk2",
    ),
    "fuel_tank_small": VisualStyle(
        shape="cylinder", primary="#d7dee8", accent="#e08a2e", secondary="#2b3642",
        metallic=0.35, roughness=0.35, label_zh="燃料储罐",
    ),
    "fuel_tank_large": VisualStyle(
        shape="cylinder", primary="#cfd8e4", accent="#e08a2e", secondary="#2b3642",
        metallic=0.35, roughness=0.35, label_zh="大型燃料储罐",
    ),
    "engine_chem_m": VisualStyle(
        shape="engine", primary="#aab6c4", accent="#f07a3f", secondary="#2a333d",
        metallic=0.08, roughness=0.65, label_zh="液体火箭发动机",
    ),
    "engine_chem_l": VisualStyle(
        shape="engine", primary="#aab6c4", accent="#f07a3f", secondary="#2a333d",
        metallic=0.08, roughness=0.65, label_zh="大型液体火箭发动机",
    ),
    "decoupler": VisualStyle(
        shape="cylinder", primary="#48525e", accent="#f0b43a", secondary="#1c232b",
        metallic=0.4, roughness=0.5, label_zh="级间分离环",
    ),
}

BY_CATEGORY: Dict[str, VisualStyle] = {
    "command": VisualStyle(
        shape="capsule", primary="#e6ecf4", accent="#c65a2e", secondary="#26303c",
        metallic=0.25, roughness=0.4, label_zh="控制舱",
    ),
    "fuel": VisualStyle(
        shape="cylinder", primary="#d7dee8", accent="#e08a2e", secondary="#2b3642",
        metallic=0.35, roughness=0.35, label_zh="储罐",
    ),
    "engine": VisualStyle(
        shape="engine", primary="#aab6c4", accent="#f07a3f", secondary="#2a333d",
        metallic=0.08, roughness=0.65, label_zh="发动机",
    ),
    "structure": VisualStyle(
        shape="cylinder", primary="#7f8a96", accent="#e0a030", secondary="#1c232b",
        metallic=0.45, roughness=0.45, label_zh="结构件",
    ),
}

FALLBACK = VisualStyle(
    shape="box", primary="#9aa6b2", accent="#e0a030", secondary="#26303c",
    metallic=0.2, roughness=0.6, label_zh="未知零件",
)


def style_for(def_id: str, part: PartDef) -> VisualStyle:
    style = BY_DEF.get(def_id)
    if style is not None:
        return style
    style = BY_CATEGORY.get(part.category)
    if style is not None:
        return style
    return FALLBACK


CATEGORY_ZH: Dict[str, str] = {
    "command": "控制舱",
    "fuel": "燃料",
    "engine": "发动机",
    "structure": "结构",
    "decoupler": "分离机构",
    "unknown": "未知",
}


def category_label(category: str) -> str:
    return CATEGORY_ZH.get(category, category or "未知")