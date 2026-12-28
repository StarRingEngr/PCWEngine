"""Ray picking against part instances addressed by ``uid`` (pure Python, no Qt)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from . import coordinates as co
from .scene import SceneDescription

Vec3 = Tuple[float, float, float]


@dataclass(frozen=True)
class PickPart:
    uid: int
    shape: str  # "cylinder" | "box" | "sphere"
    center: Vec3
    ax: Vec3  # local X axis in world
    ay: Vec3  # local Y axis (axial / rocket up) in world
    az: Vec3  # local Z axis in world
    hx: float
    hy: float
    hz: float


@dataclass(frozen=True)
class PickHit:
    uid: int
    t: float
    point: Vec3


def build_pick_parts(scene: SceneDescription, rocket_pos: Sequence[float], rocket_quat: Sequence[float]) -> List[PickPart]:
    out: List[PickPart] = []
    rq = co.quat_normalize(rocket_quat)
    rx = co.quat_rotate_vec(rq, (1.0, 0.0, 0.0))
    ry = co.quat_rotate_vec(rq, (0.0, 1.0, 0.0))
    rz = co.quat_rotate_vec(rq, (0.0, 0.0, 1.0))
    for p in scene.parts:
        if p.decorative:
            continue
        c = co.vec_add(tuple(rocket_pos), co.quat_rotate_vec(rq, p.position))
        ax = co.quat_rotate_vec(p.rotation, (1.0, 0.0, 0.0))
        ay = co.quat_rotate_vec(p.rotation, (0.0, 1.0, 0.0))
        az = co.quat_rotate_vec(p.rotation, (0.0, 0.0, 1.0))
        ax = co.quat_rotate_vec(rq, ax)
        ay = co.quat_rotate_vec(rq, ay)
        az = co.quat_rotate_vec(rq, az)
        out.append(PickPart(uid=p.uid, shape=p.pick_shape, center=(c[0], c[1], c[2]), ax=ax, ay=ay, az=az, hx=p.size[0] * 0.5, hy=p.size[1] * 0.5, hz=p.size[2] * 0.5))
    return out


def _to_local(part: PickPart, v: Sequence[float]) -> Vec3:
    return (co.vec_dot(v, part.ax), co.vec_dot(v, part.ay), co.vec_dot(v, part.az))


def ray_intersect_part(part: PickPart, origin: Sequence[float], direction: Sequence[float]) -> Optional[float]:
    rel = co.vec_sub(origin, part.center)
    o = _to_local(part, rel)
    d = _to_local(part, direction)
    best: Optional[float] = None

    def consider(t: float) -> None:
        nonlocal best
        if t > 1e-4 and (best is None or t < best):
            best = t

    if part.shape == "box":
        tmin, tmax = -1e18, 1e18
        ok = True
        for oo, dd, hh in ((o[0], d[0], part.hx), (o[1], d[1], part.hy), (o[2], d[2], part.hz)):
            if abs(dd) < 1e-12:
                if abs(oo) > hh:
                    ok = False
                    break
            else:
                t1 = (-hh - oo) / dd
                t2 = (hh - oo) / dd
                if t1 > t2:
                    t1, t2 = t2, t1
                tmin = max(tmin, t1)
                tmax = min(tmax, t2)
                if tmin > tmax:
                    ok = False
                    break
        if ok:
            consider(tmin if tmin > 1e-4 else tmax)
        return best

    if part.shape == "sphere":
        sc = (o[0] / max(part.hx, 1e-6), o[1] / max(part.hy, 1e-6), o[2] / max(part.hz, 1e-6))
        sd = (d[0] / max(part.hx, 1e-6), d[1] / max(part.hy, 1e-6), d[2] / max(part.hz, 1e-6))
        a = sd[0] ** 2 + sd[1] ** 2 + sd[2] ** 2
        b = 2.0 * (sc[0] * sd[0] + sc[1] * sd[1] + sc[2] * sd[2])
        c = sc[0] ** 2 + sc[1] ** 2 + sc[2] ** 2 - 1.0
        disc = b * b - 4.0 * a * c
        if disc >= 0.0 and a > 1e-12:
            sq = math.sqrt(disc)
            for t in ((-b - sq) / (2.0 * a), (-b + sq) / (2.0 * a)):
                consider(t)
        return best

    # cylinder along local Y
    r = max(part.hx, part.hz) * 0.94
    hy = part.hy
    a = d[0] * d[0] + d[2] * d[2]
    if a > 1e-12:
        b = 2.0 * (o[0] * d[0] + o[2] * d[2])
        c = o[0] * o[0] + o[2] * o[2] - r * r
        disc = b * b - 4.0 * a * c
        if disc >= 0.0:
            sq = math.sqrt(disc)
            for t in ((-b - sq) / (2.0 * a), (-b + sq) / (2.0 * a)):
                y = o[1] + d[1] * t
                if -hy <= y <= hy:
                    consider(t)
    # caps
    if abs(d[1]) > 1e-12:
        for ycap in (-hy, hy):
            t = (ycap - o[1]) / d[1]
            if t > 1e-4:
                x = o[0] + d[0] * t
                z = o[2] + d[2] * t
                if x * x + z * z <= r * r:
                    consider(t)
    return best


def pick_part(parts: Sequence[PickPart], origin: Sequence[float], direction: Sequence[float]) -> Optional[PickHit]:
    best: Optional[PickHit] = None
    dn = co.vec_normalize(direction)
    for p in parts:
        t = ray_intersect_part(p, origin, dn)
        if t is not None and (best is None or t < best.t):
            best = PickHit(uid=p.uid, t=t, point=co.vec_add(origin, co.vec_scale(dn, t)))
    return best


def ray_plane(origin: Sequence[float], direction: Sequence[float], plane_point: Sequence[float], normal: Sequence[float]) -> Optional[float]:
    denom = co.vec_dot(direction, normal)
    if abs(denom) < 1e-9:
        return None
    t = co.vec_dot(co.vec_sub(plane_point, origin), normal) / denom
    return t if t > 0.0 else None