"""3D attitude gizmo geometry v3 (pure Python, no Qt).

Two orthogonal rings centred on the rocket's render anchor, both **true 3D circles** projected
through the same camera that renders the vehicle:

* **orange ring** — horizontal plane (heading ring).  Its handle sits at the current target
  azimuth ``az`` (self-north-clockwise).  Dragging it casts a ray onto the horizontal plane.
* **blue ring** — vertical plane spanned by the heading vector ``h(az) = (sin az, 0, -cos az)``
  and local Up.  It is **not** a billboard: it rotates with ``az`` around Up (at az=0 it lies
  in the north-up plane seen edge-on from the classic hero view; at az=90 it faces the
  camera).  Target point on the ring is

      P = center + R * (cos(el) * h + sin(el) * Up)

  with ``el = 0`` at the shared orange/blue intersection, ``+90`` at the top and ``-90`` at the
  bottom.  Dragging the blue handle casts a ray onto the vertical plane fixed by the current
  ``az`` and reads ``el = atan2(z, s)`` (clamped to [-90, 90]; back-half hits clamp to ±90).

The core's ``Derived.attitude_target`` is the only source of truth for the displayed angles;
this module only does projection / hit-testing / pointer→angle mapping.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]

WORLD_UP: Vec3 = (0.0, 1.0, 0.0)
EAST: Vec3 = (1.0, 0.0, 0.0)
NORTH: Vec3 = (0.0, 0.0, -1.0)

RING_SEGMENTS = 128
HANDLE_HIT_PX = 20.0
RING_HIT_PX = 14.0
MIN_VISIBLE_R_PX = 6.0
RING_RADIUS_SCALE_DEFAULT = 1.35
RING_RADIUS_MIN_M = 3.0
ARROW_LENGTH_FRACTION = 0.58


def _norm(v: Sequence[float]) -> Vec3:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12:
        return (0.0, 0.0, 0.0)
    return (x / n, y / n, z / n)


def _cross(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _add(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a: Sequence[float], k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


# ---------------------------------------------------------------------- attitude math
def heading_world(az_deg: float) -> Vec3:
    """Horizontal unit vector for azimuth ``az`` (self-north, clockwise, degrees)."""
    a = math.radians(float(az_deg))
    return (math.sin(a), 0.0, -math.cos(a))


def target_direction_world(az_deg: float, el_deg: float) -> Vec3:
    """Unit direction for (azimuth, elevation) in the local ENU world frame."""
    h = heading_world(az_deg)
    e = math.radians(float(el_deg))
    ce, se = math.cos(e), math.sin(e)
    return _norm(_add(_mul(h, ce), _mul(WORLD_UP, se)))


def azimuth_elevation_from_dir(direction: Sequence[float]) -> Tuple[float, float]:
    d = _norm(direction)
    el = math.degrees(math.asin(max(-1.0, min(1.0, d[1]))))
    horiz = math.hypot(d[0], d[2])
    if horiz < 1e-9:
        return (0.0, el)
    az = math.degrees(math.atan2(d[0], -d[2])) % 360.0
    return (az, el)


def blue_plane_normal(az_deg: float) -> Vec3:
    """Horizontal normal of the vertical heading plane (unit, pointing to the right of h)."""
    h = heading_world(az_deg)
    # right of heading: cross(h, Up) = (-hz? ...) -> for az=0, h=(0,0,-1) => right=(1,0,0)
    return _norm(_cross(h, WORLD_UP))


# ---------------------------------------------------------------------- camera adapter
@dataclass
class GizmoCamera:
    position: Vec3
    forward: Vec3
    right: Vec3
    up: Vec3
    fov_deg: float
    width: int
    height: int

    @property
    def focal_px(self) -> float:
        return 0.5 * float(self.height) / math.tan(math.radians(self.fov_deg) * 0.5)

    def project(self, world: Sequence[float]) -> Optional[Tuple[float, float]]:
        rel = _sub(world, self.position)
        depth = _dot(rel, self.forward)
        if depth <= 0.05:
            return None
        f = self.focal_px
        return (0.5 * self.width + f * _dot(rel, self.right) / depth, 0.5 * self.height - f * _dot(rel, self.up) / depth)

    def ray(self, x: float, y: float) -> Tuple[Vec3, Vec3]:
        f = self.focal_px
        nx = (float(x) - 0.5 * self.width) / f
        ny = (0.5 * self.height - float(y)) / f
        d = _norm(_add(_add(self.forward, _mul(self.right, nx)), _mul(self.up, ny)))
        return self.position, d


# ---------------------------------------------------------------------- geometry record
@dataclass
class GizmoGeometry:
    visible: bool = False
    alpha: float = 0.0
    center: Vec3 = (0.0, 0.0, 0.0)
    radius_m: float = RING_RADIUS_MIN_M
    r_px: float = 0.0
    cx: float = 0.0
    cy: float = 0.0
    orange: List[float] = field(default_factory=list)
    blue: List[float] = field(default_factory=list)
    blue_back: List[float] = field(default_factory=list)
    orange_handle: Optional[Tuple[float, float]] = None
    blue_handle: Optional[Tuple[float, float]] = None
    arrow: List[float] = field(default_factory=list)
    nose: List[float] = field(default_factory=list)
    anchor: Optional[Tuple[float, float]] = None
    az_deg: float = 0.0
    el_deg: float = 0.0
    heading: Vec3 = (0.0, 0.0, -1.0)
    blue_normal: Vec3 = (1.0, 0.0, 0.0)
    orange_ok: bool = False
    blue_ok: bool = False
    camera: Optional[GizmoCamera] = None
    # 3D target point on the blue ring (render/world frame, at the anchor)
    target_point: Vec3 = (0.0, 0.0, 0.0)

    @property
    def interactive(self) -> bool:
        return bool(self.visible and self.alpha > 0.25)

    def to_qml(self) -> Dict[str, Any]:
        return {
            "visible": bool(self.visible),
            "alpha": round(float(self.alpha), 4),
            "cx": round(self.cx, 2),
            "cy": round(self.cy, 2),
            "r_px": round(self.r_px, 3),
            "orange": [round(v, 2) for v in self.orange],
            "blue": [round(v, 2) for v in self.blue],
            "blueBack": [round(v, 2) for v in self.blue_back],
            "oh": [round(self.orange_handle[0], 2), round(self.orange_handle[1], 2)] if self.orange_handle else [],
            "bh": [round(self.blue_handle[0], 2), round(self.blue_handle[1], 2)] if self.blue_handle else [],
            "arrow": [round(v, 2) for v in self.arrow],
            "nose": [round(v, 2) for v in self.nose],
            "radius_m": round(float(self.radius_m), 3),
            "az": round(float(self.az_deg), 2),
            "el": round(float(self.el_deg), 2),
            "heading": [round(v, 5) for v in self.heading],
            "blueNormal": [round(v, 5) for v in self.blue_normal],
            "orangeOk": bool(self.orange_ok),
            "blueOk": bool(self.blue_ok),
            "mode": "3d",
        }


def _project_polyline(points: Sequence[Vec3], cam: GizmoCamera) -> List[float]:
    """Project a ring, keeping the longest visible run (points behind the camera dropped)."""
    out: List[float] = []
    run: List[float] = []
    best: List[float] = []
    for p in points:
        xy = cam.project(p)
        if xy is None:
            if len(run) > len(best):
                best = run
            run = []
            continue
        run.extend([xy[0], xy[1]])
    if len(run) > len(best):
        best = run
    return best


def ring_radius_for(scene_corner_radius: float, scale: float = RING_RADIUS_SCALE_DEFAULT) -> float:
    """Ring radius in metres around the vehicle centre, from the scene bounds corner radius."""
    try:
        base = float(scene_corner_radius)
    except (TypeError, ValueError):
        base = RING_RADIUS_MIN_M
    try:
        sc = float(scale)
    except (TypeError, ValueError):
        sc = 1.0
    if not (sc == sc) or sc <= 0.0:
        sc = 1.0
    sc = max(0.8, min(2.0, sc))
    return max(RING_RADIUS_MIN_M, base * sc)


def build_gizmo(
    anchor: Sequence[float],
    radius_m: float,
    camera: GizmoCamera,
    az_deg: float,
    el_deg: float,
    body_nose_dir_world: Optional[Sequence[float]] = None,
    segments: int = RING_SEGMENTS,
) -> GizmoGeometry:
    g = GizmoGeometry()
    g.camera = camera
    g.visible = True
    g.alpha = 1.0
    g.center = (float(anchor[0]), float(anchor[1]), float(anchor[2]))
    g.radius_m = max(RING_RADIUS_MIN_M, float(radius_m))
    g.az_deg = float(az_deg) % 360.0
    g.el_deg = max(-90.0, min(90.0, float(el_deg)))
    g.heading = heading_world(g.az_deg)
    g.blue_normal = blue_plane_normal(g.az_deg)

    c = g.center
    a = camera.project(c)
    if a is not None:
        g.anchor = a
        g.cx, g.cy = a[0], a[1]
        rel = _sub(c, camera.position)
        depth = max(0.05, _dot(rel, camera.forward))
        g.r_px = g.radius_m * camera.focal_px / depth
    else:
        g.visible = False
        return g
    if g.r_px < MIN_VISIBLE_R_PX:
        # far away / sub-pixel: hide instead of drawing a degenerate ring
        g.visible = False
        g.alpha = 0.0
        return g

    R = g.radius_m
    n = max(24, int(segments))
    # ---- orange: horizontal circle (azimuth)
    orange_pts: List[Vec3] = []
    for i in range(n):
        ph = 2.0 * math.pi * i / n
        orange_pts.append(_add(c, _add(_mul(EAST, R * math.cos(ph)), _mul(NORTH, R * math.sin(ph)))))
    g.orange = _project_polyline(orange_pts, camera)
    g.orange_ok = len(g.orange) >= 8

    # ---- blue: true vertical circle in the plane spanned by h(az) and Up
    h = g.heading
    blue_pts: List[Vec3] = []
    for i in range(n):
        ph = 2.0 * math.pi * i / n
        blue_pts.append(_add(c, _add(_mul(h, R * math.cos(ph)), _mul(WORLD_UP, R * math.sin(ph)))))
    # front half: cos(ph) >= 0 -> ph in [-pi/2, pi/2]; back half the rest
    half = n // 2
    front_pts: List[Vec3] = []
    for i in range(half + 1):
        ph = -math.pi * 0.5 + math.pi * i / half
        front_pts.append(_add(c, _add(_mul(h, R * math.cos(ph)), _mul(WORLD_UP, R * math.sin(ph)))))
    # v5: back half is the exact complement of the front half (-pi/2..+pi/2):
    # +pi/2..+3pi/2, closing back at -pi/2 so the blue ring is a full 360° circle.
    back_pts: List[Vec3] = []
    for i in range(half + 1):
        ph = math.pi * 0.5 + math.pi * i / half
        back_pts.append(_add(c, _add(_mul(h, R * math.cos(ph)), _mul(WORLD_UP, R * math.sin(ph)))))
    g.blue = _project_polyline(front_pts, camera)
    g.blue_back = _project_polyline(back_pts, camera)
    g.blue_ok = len(g.blue) >= 4 or len(g.blue_back) >= 8

    # ---- handles (v5: orange handle uses the unified heading_world convention:
    # az=0 -> north -Z, az=90 -> east +X; never EAST*cos+NORTH*sin)
    oh_world = _add(c, _mul(g.heading, R))
    g.orange_handle = camera.project(oh_world)
    tp = _add(c, _add(_mul(h, R * math.cos(math.radians(g.el_deg))), _mul(WORLD_UP, R * math.sin(math.radians(g.el_deg)))))
    g.target_point = tp
    g.blue_handle = camera.project(tp)

    # ---- target arrow (centre -> target handle on the blue ring) + current nose
    if g.blue_handle is not None:
        g.arrow = [a[0], a[1], g.blue_handle[0], g.blue_handle[1]]
    if body_nose_dir_world is not None:
        nd = _norm(body_nose_dir_world)
        if _dot(nd, nd) > 0.5:
            np_exit = _add(c, _mul(nd, R * ARROW_LENGTH_FRACTION))
            nx = camera.project(np_exit)
            if nx is not None:
                g.nose = [a[0], a[1], nx[0], nx[1]]
    return g


# ---------------------------------------------------------------------- hit testing
def point_segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    L2 = vx * vx + vy * vy
    if L2 < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / L2))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def _flatten_polyline(pts: Sequence[Any]) -> List[float]:
    """Accept either a flat ``[x0,y0,x1,y1,...]`` list or a list of ``(x, y)`` pairs."""
    if len(pts) == 0:
        return []
    if isinstance(pts[0], (tuple, list)):
        out: List[float] = []
        for p in pts:
            out.extend([float(p[0]), float(p[1])])
        return out
    return [float(v) for v in pts]


def dist_to_polyline(px: float, py: float, pts: Sequence[Any]) -> float:
    flat = _flatten_polyline(pts)
    if len(flat) < 4:
        if len(flat) == 2:
            return math.hypot(px - flat[0], py - flat[1])
        return float("inf")
    best = float("inf")
    for i in range(0, len(flat) - 3, 2):
        d = point_segment_distance(px, py, flat[i], flat[i + 1], flat[i + 2], flat[i + 3])
        if d < best:
            best = d
    return best


def polyline_nearest_param(px: float, py: float, pts: Sequence[float]) -> float:
    """Return the normalised [0,1] parameter of the closest point on an open polyline."""
    if len(pts) < 4:
        return 0.5
    best = float("inf")
    best_t = 0.0
    n_seg = (len(pts) - 2) // 2
    for s in range(n_seg):
        ax, ay = pts[2 * s], pts[2 * s + 1]
        bx, by = pts[2 * s + 2], pts[2 * s + 3]
        vx, vy = bx - ax, by - ay
        L2 = vx * vx + vy * vy
        if L2 < 1e-12:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
        d = math.hypot(px - (ax + t * vx), py - (ay + t * vy))
        if d < best:
            best = d
            best_t = (s + t) / max(1, n_seg)
    return best_t


def hit_test(geom: GizmoGeometry, mx: float, my: float) -> Optional[str]:
    """Return "orange" | "blue" | None.  Handles win over ring bodies."""
    if not geom.interactive:
        return None
    best: Optional[str] = None
    best_d = float("inf")
    if geom.orange_handle is not None:
        d = math.hypot(mx - geom.orange_handle[0], my - geom.orange_handle[1])
        if d <= HANDLE_HIT_PX and d < best_d:
            best, best_d = "orange", d
    if geom.blue_handle is not None:
        d = math.hypot(mx - geom.blue_handle[0], my - geom.blue_handle[1])
        if d <= HANDLE_HIT_PX and d - 2.0 < best_d:
            best, best_d = "blue", d - 2.0
    if best is not None:
        return best
    do = dist_to_polyline(mx, my, geom.orange)
    db = min(dist_to_polyline(mx, my, geom.blue), dist_to_polyline(mx, my, geom.blue_back))
    if do <= RING_HIT_PX and do <= db:
        return "orange"
    if db <= RING_HIT_PX:
        return "blue"
    return None


# ---------------------------------------------------------------------- dragging
def drag_orange(geom: GizmoGeometry, mx: float, my: float, last_az: float) -> float:
    """Ray -> horizontal plane through the anchor; returns unwrapped azimuth (deg)."""
    cam = geom.camera
    if cam is None:
        return last_az
    o, d = cam.ray(mx, my)
    c = geom.center
    denom = d[1]
    if abs(denom) > 0.06:
        t = (c[1] - o[1]) / denom
        if t > 0.0:
            px = o[0] + d[0] * t - c[0]
            pz = o[2] + d[2] * t - c[2]
            az = math.degrees(math.atan2(px, -pz)) % 360.0
            return unwrap_azimuth(az, last_az)
    # ring nearly edge-on: fall back to the nearest parameter along the projected ring
    if len(geom.orange) >= 8:
        tparam = polyline_nearest_param(mx, my, geom.orange)
        ph = 2.0 * math.pi * tparam
        # orange samples: p(ph) = EAST*cos(ph) + NORTH*sin(ph)  (ph=0 is East = az 90°)
        az = math.degrees(math.atan2(math.cos(ph), math.sin(ph))) % 360.0
        return unwrap_azimuth(az, last_az)
    return last_az


def _projected_blue_theta(geom: GizmoGeometry, mx: float, my: float, ref_theta_deg: float) -> float:
    """Nearest point on the FULL projected blue ring (front + back half), continuous θ (deg)."""
    cam = geom.camera
    if cam is None:
        return float(ref_theta_deg)
    c = geom.center
    R = geom.radius_m
    h = geom.heading
    n = 192
    pts: List[Optional[Tuple[float, float]]] = []
    for i in range(n + 1):
        th = 2.0 * math.pi * (i % n) / n
        p = _add(c, _add(_mul(h, R * math.cos(th)), _mul(WORLD_UP, R * math.sin(th))))
        pts.append(cam.project(p))
    best_d = float("inf")
    segs: List[Tuple[float, float, float]] = []
    for i in range(n):
        a = pts[i]
        b = pts[i + 1]
        if a is None or b is None:
            continue
        vx, vy = b[0] - a[0], b[1] - a[1]
        L2 = vx * vx + vy * vy
        if L2 < 1e-12:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((mx - a[0]) * vx + (my - a[1]) * vy) / L2))
        d = math.hypot(mx - (a[0] + t * vx), my - (a[1] + t * vy))
        th = 360.0 * (i + t) / n
        segs.append((d, th, 0.0))
        if d < best_d:
            best_d = d
    # Edge-on views project front and back ring halves onto the same screen line.  Keep every
    # near-tied candidate and pick the θ branch nearest the previous angle (no ±90 clamp).
    best_th = float(ref_theta_deg)
    best_gap = float("inf")
    tol = max(0.75, best_d * 0.02 + 0.25)
    for d, th, _ in segs:
        if d <= best_d + tol:
            cand = _nearest_theta(th, ref_theta_deg)
            gap = abs(cand - float(ref_theta_deg))
            if gap < best_gap:
                best_gap = gap
                best_th = cand
    return best_th


def drag_blue(geom: GizmoGeometry, mx: float, my: float, last_az: float, last_el: float = 0.0) -> float:
    """Ray -> vertical target circle; returns *unwrapped* continuous θ (deg), no ±90° clamp.

    ``last_el`` is kept as the continuous reference angle (legacy callers pass their previous
    spherical angle).  Crossing zenith/nadir or the back half keeps θ winding instead of
    folding to ±90°, and degenerate edge-on views fall back to the nearest point on the full
    projected circle.
    """
    return blue_theta_from_ray(geom, mx, my, float(last_el))


def unwrap_azimuth(az_deg: float, ref_deg: float) -> float:
    d = (float(az_deg) - float(ref_deg) + 180.0) % 360.0 - 180.0
    return float(ref_deg) + d


# ---------------------------------------------------------------------- v7: 360° blue ring
def _nearest_theta(ang_deg: float, ref_theta_deg: float) -> float:
    """Return ``ang_deg + 360k`` closest to ``ref_theta_deg`` (continuous winding)."""
    return float(ang_deg) + 360.0 * round((float(ref_theta_deg) - float(ang_deg)) / 360.0)


def blue_theta_from_ray(geom: GizmoGeometry, mx: float, my: float, last_theta_deg: float = 0.0) -> float:
    """Ray -> vertical target circle (heading plane); returns *unwrapped* circle angle θ (deg).

    The circle point is ``h(az0)*cos θ + Up*sin θ``.  θ keeps accumulating past ±90°/±180°
    so the caller can cross zenith/nadir without folding at ±90°.
    """
    cam = geom.camera
    if cam is None:
        return float(last_theta_deg)
    o, d = cam.ray(mx, my)
    c = geom.center
    n = geom.blue_normal
    denom = _dot(d, n)
    if abs(denom) > 1e-4:
        t = _dot(_sub(c, o), n) / denom
        if t > 0.0:
            hit = _add(o, _mul(d, t))
            rel = _sub(hit, c)
            s = _dot(rel, geom.heading)
            z = _dot(rel, WORLD_UP)
            if s * s + z * z > 1e-12:
                return _nearest_theta(math.degrees(math.atan2(z, s)), last_theta_deg)
    # Degenerate view (looking along the heading-plane normal / at the anchor): use the
    # nearest point on the FULL projected circle so back-half and >±90° angles stay defined.
    return _projected_blue_theta(geom, mx, my, last_theta_deg)


def blue_theta_from_target(az_deg: float, el_deg: float, base_az_deg: float, ref_theta_deg: float = 0.0) -> float:
    """Inverse: full target direction (az, el) -> θ on the ring based at ``base_az``."""
    a = math.radians(float(az_deg) % 360.0)
    e = math.radians(max(-90.0, min(90.0, float(el_deg))))
    dir_w = (math.sin(a) * math.cos(e), math.sin(e), -math.cos(a) * math.cos(e))
    b = math.radians(float(base_az_deg) % 360.0)
    h = (math.sin(b), 0.0, -math.cos(b))
    s = dir_w[0] * h[0] + dir_w[1] * h[1] + dir_w[2] * h[2]
    z = dir_w[1]
    if s * s + z * z < 1e-12:
        return float(ref_theta_deg)
    return _nearest_theta(math.degrees(math.atan2(z, s)), ref_theta_deg)


def target_from_blue_theta(theta_deg: float, base_az_deg: float, last_az_deg: Optional[float] = None) -> Tuple[float, float]:
    """Unwrapped θ -> normalized ``(az, el)``.

    - Front half (cos θ >= 0): azimuth stays ``base_az``.
    - Back half (cos θ < 0): azimuth flips 180° immediately; elevation = asin(sin θ)
      transitions continuously through the pole.
    - Exact pole: azimuth keeps ``last_az_deg`` when given (defined, no NaN), or base az.
    """
    th = math.radians(float(theta_deg))
    s = math.sin(th)
    c = math.cos(th)
    el = math.degrees(math.asin(max(-1.0, min(1.0, s))))
    base = float(base_az_deg) % 360.0
    if abs(c) < 1e-9:
        az = base if last_az_deg is None else float(last_az_deg) % 360.0
    elif c >= 0.0:
        az = base
    else:
        az = (base + 180.0) % 360.0
    return az, el


def blue_ring_heading(theta_deg: float, base_az_deg: float, last_az_deg: Optional[float] = None) -> Vec3:
    """Unit heading vector for the orange ring at the same θ (orange flips after a pole)."""
    az, _ = target_from_blue_theta(theta_deg, base_az_deg, last_az_deg)
    return heading_world(az)