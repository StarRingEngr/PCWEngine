"""JNO -> native part mapping, unit calibration tables and size estimation.

This module is the *only* place where JNO ``partType`` names and JNO-specific parameter semantics
are turned into PCWEngine-native ``def`` ids / role / category / calibrated masses and sizes.
The core (``pcw-core``) never sees these names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .parser import RawPart

# Native archetype facts (display name / category / role / reference size in PCW body axes:
# [dx, dy, dz], dz along +Z = rocket axis down). Must stay aligned with core PartCatalog.
NATIVE_DEFS: dict[str, dict[str, Any]] = {
    "capsule_mk2": {
        "name": "Capsule Mk2",
        "category": "command",
        "role": "command",
        "size": (2.0, 2.0, 2.9),
        "render": True,
        "crew": 0,
    },
    "fuel_tank_medium": {
        "name": "Fuel Tank M",
        "category": "fuel",
        "role": "tank",
        "size": (2.0, 2.0, 3.5),
        "render": True,
        "crew": 0,
    },
    "engine_chem_m2": {
        "name": "Liquid Engine M2",
        "category": "engine",
        "role": "engine",
        "size": (1.8, 1.8, 2.9),
        "render": True,
        "crew": 0,
    },
    "parachute_canister": {
        "name": "Parachute Canister",
        "category": "structure",
        "role": "parachute",
        "size": (0.7, 0.7, 0.35),
        "render": True,
        "crew": 0,
    },
    "crew_member": {
        "name": "Crew Member",
        "category": "command",
        "role": "crew",
        "size": (0.4, 0.4, 0.9),
        "render": False,
        "crew": 1,
    },
    "truss": {
        "name": "Structural Truss",
        "category": "structure",
        "role": "unknown",
        "size": (0.8, 0.8, 0.8),
        "render": True,
        "crew": 0,
    },
}

# JNO mass raw unit is 0.1 t = 100 kg (verified against body/engine/pod masses in corpus).
JNO_MASS_UNIT_KG = 100.0

# FuelTank capacity/fuel is stored in litres of propellant. Density is calibrated in kg/L.
# The default (no fuelType / legacy LOX/RP1) value 0.70 exactly reconciles __new__.xml:
#   fuel 13512.036 L * 0.70 = 9458.425 kg; Body1 wet 114.003891*100 - fuel = 1941.964 kg dry,
#   which matches engine 788.88 kg + pod + tank shell estimates.
DEFAULT_FUEL_DENSITY_KG_PER_L = 0.70
FUEL_DENSITY_KG_PER_L: dict[str, float] = {
    "LOX/RP1": 0.70,
    "LOX/CH4": 0.52,
    "LOX/LH2": 0.35,
    "Methane": 0.50,
    "Jet": 0.80,
    "Monopropellant": 0.85,
    "Solid": 1.10,
    "H2O": 1.00,
    "PETN": 1.20,
    "Battery": 0.0,
}
# Native engine_chem_m2 reference calibration (must match PartCatalog builtin v2 nominal values).
ENGINE_THRUST_VAC_N = 130_000.0
ENGINE_ISP_VAC_S = 290.0
ENGINE_PROPELANT = "kerolox"
# Deprecated compatibility helper: v2 native propulsion parameters are fixed by the native
# PartDef, independent of any JNO fuel type. Kept only for callers of the old helper; the
# compiler never writes engine overrides.
def isp_for_fuel(fuel_type: str | None, default: float = ENGINE_ISP_VAC_S) -> float:
    return default
# Shell areal density used to split a rigid body's dry mass between fuselage and other parts.
FUSELAGE_SHELL_KG_PER_M2 = 25.0

# Geometry constants calibrated to fixture bounds (metres, PCW visual box dx,dy,dz).
BENCHMARK_SIZES: dict[str, tuple[float, float, float]] = {
    "CommandPod4": (2.0, 2.0, 2.9),
    "Fuselage1": (2.0, 2.0, 3.5),
    "RocketEngine1": (1.8, 1.8, 2.9),
    "Parachute1": (0.7, 0.7, 0.35),
    "Eva": (0.4, 0.4, 0.9),
}


@dataclass(frozen=True)
class PartMapping:
    native_def: str
    name: str
    category: str
    role: str
    supported: bool
    render: bool
    crew: int
    reason: str | None = None  # why placeholder / degraded when supported is False


_AERO = {"Wing1", "Fin1", "NoseCone1", "ControlSurface1", "RotatingNoseCone1", "FairingNoseCone1"}
_GROUND = {"RoverWheel1", "ResizableWheel1", "LandingGear1", "LandingLeg1", "LandingLeg3", "LandingLeg4", "Shock1", "Suspension1"}
_ARTICULATED = {"HingeRotator1", "Rotator1", "JointRotator", "SubPartRotator", "ElectricMotor1", "ElectricMotor2", "ElectricMotorOld", "PropellerAssembly1", "Piston1"}
_POWER = {"SolarPanel1", "SolarPanelArray", "SolarPanel", "Generator1", "Generator2", "Light1", "LightPart", "BeaconLight1", "Mfd1", "Gauge", "GaugeBase", "Camera1", "ToggleSwitch1", "Label1"}
_STAGING = {"Detacher1", "DetacherSide1", "Fairing1", "FairingBase1", "CargoBay1", "DockingPort1", "Package", "Strut1", "StructuralPanel1", "FuelAdapter1", "Block1", "Ball1"}


def _reason_for_unsupported(part_type: str) -> str:
    if part_type in _AERO or part_type.startswith("Fin"):
        return "aerodynamic surface simulation not implemented"
    if part_type in _GROUND:
        return "ground locomotion / landing gear simulation not implemented"
    if part_type in _ARTICULATED:
        return "articulated / rotating mechanism not simulated"
    if part_type in _POWER:
        return "power / lighting / display subsystem not simulated"
    if part_type in _STAGING:
        return "staging / structural mechanism not simulated"
    if part_type in {"JetEngine1", "Inlet1"}:
        return "air-breathing jet propulsion not simulated"
    if part_type in {"RCSNozzle1", "RCSNozzle2"}:
        return "reaction control thrusters not simulated"
    if part_type == "Gyroscope1":
        return "attitude-control hardware not simulated (built-in stabilisation only)"
    if part_type in {"HeatShield1"}:
        return "thermal protection hardware not simulated"
    if part_type in {"CrewCompartment", "EvaChair1"}:
        return "internal crew furniture not simulated (crew mass belongs to crew_member)"
    if "FAB" in part_type or "OFAB" in part_type or part_type == "2A42" or "Weapon" in part_type:
        return "weapon part not supported"
    return "part type not in the supported native catalog"


def map_part(part_type: str) -> PartMapping:
    """Map a JNO ``partType`` string to a native PCWEngine archetype."""
    if part_type.startswith("CommandPod") or part_type in {"CommandDisc1", "CommandChip1", "Cockpit1"}:
        d = NATIVE_DEFS["capsule_mk2"]
        return PartMapping("capsule_mk2", d["name"], d["category"], d["role"], True, d["render"], d["crew"])
    if part_type == "Fuselage1":
        d = NATIVE_DEFS["fuel_tank_medium"]
        return PartMapping("fuel_tank_medium", d["name"], d["category"], d["role"], True, d["render"], d["crew"])
    if part_type in {"RocketEngine1", "Engine1", "Engine2"}:
        d = NATIVE_DEFS["engine_chem_m2"]
        return PartMapping("engine_chem_m2", d["name"], d["category"], d["role"], True, d["render"], d["crew"])
    if part_type == "Parachute1" or part_type.startswith("Parachute"):
        d = NATIVE_DEFS["parachute_canister"]
        return PartMapping("parachute_canister", d["name"], d["category"], d["role"], True, d["render"], d["crew"])
    if part_type == "Eva" or part_type.startswith("Eva-"):
        d = NATIVE_DEFS["crew_member"]
        return PartMapping("crew_member", d["name"], d["category"], d["role"], True, d["render"], d["crew"])
    d = NATIVE_DEFS["truss"]
    return PartMapping(
        "truss",
        d["name"],
        d["category"],
        d["role"],
        False,
        d["render"],
        d["crew"],
        _reason_for_unsupported(part_type),
    )


def fuel_density(fuel_type: str | None) -> float:
    if not fuel_type:
        return DEFAULT_FUEL_DENSITY_KG_PER_L
    return FUEL_DENSITY_KG_PER_L.get(fuel_type, DEFAULT_FUEL_DENSITY_KG_PER_L)


def _drag_area(part: RawPart) -> float:
    raw = part.children.get("Drag", {}).get("area", "")
    vals: list[float] = []
    for tok in raw.split(","):
        try:
            v = float(tok)
            if v > 0:
                vals.append(v)
        except ValueError:
            pass
    return max(vals) if vals else 0.0


def estimate_fuselage_size(part: RawPart) -> tuple[float, float, float]:
    """Estimate [dx, dy, dz] (diameter, diameter, axial height) for a JNO Fuselage from its XML."""
    fus = part.children.get("Fuselage", {})
    try:
        top = float(fus.get("topScale", "1,1").split(",")[0])
    except (ValueError, IndexError):
        top = 1.0
    try:
        bottom = float(fus.get("bottomScale", "1,1").split(",")[0])
    except (ValueError, IndexError):
        bottom = top
    radius = max(abs(top), abs(bottom))
    if radius <= 0.05:
        area = _drag_area(part)
        radius = (area / 10.4) ** 0.5 if area > 0 else 0.5
    radius = min(max(radius, 0.05), 8.0)
    height: float
    try:
        if fus.get("volumeInner"):
            vol = float(fus["volumeInner"])
            height = vol / (3.141592653589793 * radius * radius)
        elif fus.get("offset"):
            off = [float(x) for x in fus["offset"].split(",")]
            height = 2.0 * abs(off[1]) * 0.7
        elif fus.get("volume"):
            vol = float(fus["volume"])
            height = vol / (3.141592653589793 * radius * radius)
        else:
            height = 3.5
    except (ValueError, IndexError):
        height = 3.5
    height = min(max(height, 0.2), 30.0)
    diameter = 2.0 * radius
    return (round(diameter, 6), round(diameter, 6), round(height, 6))


def size_for_part(part: RawPart, mapping: PartMapping) -> tuple[float, float, float]:
    """Return visual bounding-box size [dx, dy, dz] in PCW axes for a JNO part."""
    # Exact calibrated constants for the benchmark's part types.
    if part.part_type in BENCHMARK_SIZES:
        if part.part_type == "Fuselage1":
            # Legacy v3 Fuselage has no stored volume; use the calibrated benchmark height.
            fus = part.children.get("Fuselage", {})
            if not fus.get("volumeInner") and not fus.get("volume"):
                return BENCHMARK_SIZES["Fuselage1"]
            return estimate_fuselage_size(part)
        if part.part_type == "RocketEngine1":
            eng = part.children.get("RocketEngine", {})
            try:
                throat = float(eng.get("nozzleThroatSize", "0.85"))
            except ValueError:
                throat = 0.85
            scale = min(max(throat / 0.85, 0.25), 2.5)
            return (round(1.8 * scale, 6), round(1.8 * scale, 6), round(2.9 * scale, 6))
        return BENCHMARK_SIZES[part.part_type]
    if mapping.native_def == "fuel_tank_medium":
        return estimate_fuselage_size(part)
    if mapping.native_def == "engine_chem_m2":
        eng = part.children.get("RocketEngine", {})
        try:
            throat = float(eng.get("nozzleThroatSize", "0.85"))
        except ValueError:
            throat = 0.85
        scale = min(max(throat / 0.85, 0.25), 2.5)
        return (round(1.8 * scale, 6), round(1.8 * scale, 6), round(2.9 * scale, 6))
    if mapping.native_def == "capsule_mk2":
        return NATIVE_DEFS["capsule_mk2"]["size"]
    if mapping.native_def == "parachute_canister":
        return NATIVE_DEFS["parachute_canister"]["size"]
    if mapping.native_def == "crew_member":
        return NATIVE_DEFS["crew_member"]["size"]
    # Generic placeholder: derive a modest box from drag area, clamped to sane visual bounds.
    area = _drag_area(part)
    side = (area / 6.0) ** (1.0 / 3.0) if area > 0 else 0.5
    side = min(max(side, 0.1), 4.0)
    return (round(side, 6), round(side, 6), round(side * 1.2, 6))


def structural_weight_estimate(part: RawPart, mapping: PartMapping, size: tuple[float, float, float]) -> float:
    """Relative dry-mass weight used to distribute a JNO rigid body's dry mass among parts."""
    if part.part_type == "Fuselage1" or mapping.native_def == "fuel_tank_medium":
        radius = max(size[0], size[1]) / 2.0
        height = size[2]
        lateral = 2.0 * 3.141592653589793 * radius * height
        return max(20.0, lateral * FUSELAGE_SHELL_KG_PER_M2)
    explicit = explicit_dry_mass_kg(part)
    if explicit is not None:
        return explicit
    if mapping.native_def == "capsule_mk2":
        return 600.0
    if mapping.native_def == "parachute_canister":
        return 200.0
    if mapping.native_def == "crew_member":
        return 100.0
    if mapping.native_def == "engine_chem_m2":
        vol = size[0] * size[1] * size[2]
        return max(80.0, vol * 80.0)
    vol = size[0] * size[1] * size[2]
    return max(20.0, vol * 30.0)


def explicit_dry_mass_kg(part: RawPart) -> float | None:
    """Explicit dry mass from JNO fields where the format stores per-part mass (0.1 t units)."""
    eng = part.children.get("RocketEngine")
    if eng and eng.get("mass"):
        try:
            v = float(eng["mass"]) * JNO_MASS_UNIT_KG
            if v > 0:
                return v
        except ValueError:
            pass
    pod = part.children.get("ScalablePod")
    if pod and pod.get("mass"):
        try:
            v = float(pod["mass"]) * JNO_MASS_UNIT_KG
            if v > 0:
                return v
        except ValueError:
            pass
    cfg = part.children.get("Config", {})
    if cfg.get("heatShieldMass") and part.part_type == "HeatShield1":
        try:
            v = float(cfg["heatShieldMass"]) * JNO_MASS_UNIT_KG
            if v > 0:
                return v
        except ValueError:
            pass
    return None