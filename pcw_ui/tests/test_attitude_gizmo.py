"""Pure-Python tests for the v3 3D attitude dual-ring gizmo.

v3 contract (task book §4): both rings are **true 3D circles** projected through the scene
camera.  The orange ring lies in the local horizontal plane; the blue ring lies in the vertical
plane spanned by the heading vector ``h(az)`` and ``Up`` and therefore rotates with ``az``
around Up.  It is never a billboard: seen from the side (az=0, camera south) it is edge-on, at
az=90 it faces a south camera.

Convention (render/ENU frame): +X east, +Y up, -Z north; ``h(az) = (sin az, 0, -cos az)``.
"""

from __future__ import annotations

import json
import math

import pytest

from pcw_ui.render import attitude_gizmo as ag
from pcw_ui.render.attitude_gizmo import (
    ARROW_LENGTH_FRACTION,
    HANDLE_HIT_PX,
    RING_HIT_PX,
    RING_RADIUS_MIN_M,
    RING_SEGMENTS,
    GizmoCamera,
    GizmoGeometry,
    blue_plane_normal,
    build_gizmo,
    dist_to_polyline,
    drag_blue,
    drag_orange,
    heading_world,
    hit_test,
    ring_radius_for,
    target_direction_world,
    unwrap_azimuth,
)

W, H = 1600.0, 1000.0
ANCHOR = (0.0, 4.0, 0.0)
RADIUS = 4.0


def _camera_at(position, target=ANCHOR, fov=42.0, width=W, height=H):
    pos = (float(position[0]), float(position[1]), float(position[2]))
    fwd = ag._norm(ag._sub(target, pos))
    right = ag._norm(ag._cross(fwd, ag.WORLD_UP))
    up = ag._norm(ag._cross(right, fwd))
    return GizmoCamera(position=pos, forward=fwd, right=right, up=up, fov_deg=fov, width=width, height=height)


def _south_level():
    """Camera due south of the anchor, level, looking north (-Z)."""
    return _camera_at((0.0, 4.0, 20.0))


def _south_elevated():
    """Camera above and south of the anchor, looking down at ~27°."""
    return _camera_at((0.0, 14.0, 18.0))


def _east_level():
    """Camera due east of the anchor, level, looking west (-X)."""
    return _camera_at((20.0, 4.0, 0.0))


def _pts(flat):
    return [(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)]


def _bbox(flat):
    pts = _pts(flat)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), max(xs), min(ys), max(ys)


# ---------------------------------------------------------------------- camera model
def test_gizmo_camera_projection_is_centred_and_y_up():
    cam = _south_level()
    c = cam.project(ANCHOR)
    assert c == pytest.approx((W * 0.5, H * 0.5), abs=1e-6)
    up_pt = cam.project((ANCHOR[0], ANCHOR[1] + 2.0, ANCHOR[2]))
    right_pt = cam.project((ANCHOR[0] + 2.0, ANCHOR[1], ANCHOR[2]))
    assert up_pt[1] < c[1] and up_pt[0] == pytest.approx(c[0])
    assert right_pt[0] > c[0] and right_pt[1] == pytest.approx(c[1])
    assert cam.project((0.0, 4.0, 30.0)) is None  # behind the camera
    o, d = cam.ray(*right_pt)
    assert ag._dot(d, ag._sub((ANCHOR[0] + 2.0, ANCHOR[1], ANCHOR[2]), o)) > 0.0


# ---------------------------------------------------------------------- radius / directions
def test_ring_radius_has_minimum_and_clamped_scale():
    assert ring_radius_for(10.0) == pytest.approx(13.5)  # 10 * RING_RADIUS_SCALE_DEFAULT
    assert ring_radius_for(0.5) == pytest.approx(RING_RADIUS_MIN_M)
    assert ring_radius_for(10.0, 9.9) == pytest.approx(20.0)  # scale clamped to 2.0
    assert ring_radius_for(10.0, 0.01) == pytest.approx(8.0)  # scale clamped to 0.8
    assert ring_radius_for(float("nan"), 1.0) == pytest.approx(RING_RADIUS_MIN_M)


def test_target_direction_matches_azimuth_elevation_convention():
    for got, want in (
        (target_direction_world(0.0, 0.0), (0, 0, -1)),   # north
        (target_direction_world(90.0, 0.0), (1, 0, 0)),  # east
        (target_direction_world(0.0, 90.0), (0, 1, 0)),  # up
        (target_direction_world(180.0, 0.0), (0, 0, 1)),  # south
        (target_direction_world(270.0, 0.0), (-1, 0, 0)),  # west
    ):
        assert got == pytest.approx(want, abs=1e-9)


def test_azimuth_elevation_roundtrip_and_zenith_degeneracy():
    for az in (0.0, 17.5, 90.0, 179.0, 181.0, 270.0, 359.5):
        for el in (-80.0, -30.0, 0.0, 25.0, 60.0, 88.0):
            d = target_direction_world(az, el)
            got_az, got_el = ag.azimuth_elevation_from_dir(d)
            assert got_el == pytest.approx(el, abs=1e-6)
            diff = abs(((got_az - az + 540.0) % 360.0) - 180.0)
            assert diff < 1e-5, (az, el, got_az)
    assert ag.azimuth_elevation_from_dir((0.0, 1.0, 0.0)) == (0.0, pytest.approx(90.0))
    assert ag.azimuth_elevation_from_dir((0.0, -1.0, 0.0)) == (0.0, pytest.approx(-90.0))


def test_blue_plane_normal_is_horizontal_and_perpendicular_to_heading():
    for az in (0.0, 45.0, 90.0, 210.0):
        h = heading_world(az)
        n = blue_plane_normal(az)
        assert n[1] == pytest.approx(0.0, abs=1e-12)
        assert ag._dot(h, n) == pytest.approx(0.0, abs=1e-9)
        assert math.sqrt(sum(c * c for c in n)) == pytest.approx(1.0)


# ---------------------------------------------------------------------- build_gizmo
def test_gizmo_has_an_orange_full_ring_and_a_blue_vertical_3d_ring():
    cam = _south_elevated()
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=45.0, body_nose_dir_world=(0.0, 1.0, 0.0))
    assert g.visible and g.interactive
    assert g.orange_ok and g.blue_ok
    # orange: full closed horizontal ring (128 sampled points → ≥ 128 projected points)
    assert len(g.orange) >= 2 * RING_SEGMENTS
    assert len(g.blue) >= 2 * (RING_SEGMENTS // 2)  # front semicircle
    assert g.orange_handle is not None and g.blue_handle is not None
    assert g.arrow is not None and len(g.nose) >= 4
    assert g.center == pytest.approx(ANCHOR, abs=1e-9)
    assert g.heading == pytest.approx((0.0, 0.0, -1.0), abs=1e-9)
    assert g.blue_normal == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)
    # handles sit on the projected rings
    assert dist_to_polyline(g.orange_handle[0], g.orange_handle[1], g.orange) < 0.05
    assert dist_to_polyline(g.blue_handle[0], g.blue_handle[1], g.blue + g.blue_back) < 0.05
    # target arrow ends at the target handle on the blue ring
    assert g.arrow[2] == pytest.approx(g.blue_handle[0], abs=1e-6)
    assert g.arrow[3] == pytest.approx(g.blue_handle[1], abs=1e-6)
    json.dumps(g.to_qml())


def test_target_point_follows_elevation_on_the_blue_ring():
    cam = _south_elevated()
    c = cam.project(ANCHOR)
    top = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=90.0)
    level = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=0.0)
    bottom = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=-90.0)
    assert top.blue_handle[0] == pytest.approx(c[0], abs=1e-6) and top.blue_handle[1] < c[1] - 10.0
    assert bottom.blue_handle[0] == pytest.approx(c[0], abs=1e-6) and bottom.blue_handle[1] > c[1] + 10.0
    # el=0: target point = centre + R * h(az); for az=0 it is the north point of the orange ring
    assert level.target_point == pytest.approx((ANCHOR[0], ANCHOR[1], ANCHOR[2] - RADIUS), abs=1e-9)
    # the target point is a true 3D point: el=0 at az=0 coincides with the orange ring's north point
    assert dist_to_polyline(level.blue_handle[0], level.blue_handle[1], level.orange) < 0.05
    end_dir = target_direction_world(0.0, 90.0)
    assert top.target_point == pytest.approx(
        (ANCHOR[0] + end_dir[0] * RADIUS, ANCHOR[1] + end_dir[1] * RADIUS, ANCHOR[2] + end_dir[2] * RADIUS), abs=1e-9
    )
    # world-space nose indicator: 0.58 R along the body nose direction
    g45 = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=45.0, body_nose_dir_world=(0.0, 1.0, 0.0))
    nose_pt = (ANCHOR[0], ANCHOR[1] + RADIUS * ARROW_LENGTH_FRACTION, ANCHOR[2])
    assert g45.nose[2] == pytest.approx(cam.project(nose_pt)[0], abs=1e-6)
    assert g45.nose[3] == pytest.approx(cam.project(nose_pt)[1], abs=1e-6)
    # the target arrow/handle is aligned with the blue ring radius (centre → P at R)
    d45 = target_direction_world(0.0, 45.0)
    want45 = (ANCHOR[0] + d45[0] * RADIUS, ANCHOR[1] + d45[1] * RADIUS, ANCHOR[2] + d45[2] * RADIUS)
    assert g45.target_point == pytest.approx(want45, abs=1e-9)
    assert g45.arrow[2] == pytest.approx(cam.project(want45)[0], abs=1e-6)
    assert g45.arrow[3] == pytest.approx(cam.project(want45)[1], abs=1e-6)


@pytest.mark.parametrize("az", [0.0, 45.0, 90.0])
def test_blue_ring_projects_as_a_true_3d_circle_with_changing_width(az):
    """From a fixed south camera the blue ring width tracks |cos/sin| of az: line → ellipse → circle."""
    cam = _south_level()
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=az, el_deg=0.0)
    x0, x1, y0, y1 = _bbox(g.blue + g.blue_back)
    width = x1 - x0
    height = y1 - y0
    # height is always the full diameter 2*r_px (vertical ring seen level)
    assert height == pytest.approx(2.0 * g.r_px, rel=0.03)
    # projected width of a circle of radius R spanning (h, Up): 2 R |sin az| (small perspective asymmetry)
    assert width == pytest.approx(2.0 * g.r_px * abs(math.sin(math.radians(az))), rel=0.06, abs=1e-6)
    # the front semicircle always starts at the centre line and bulges towards the heading side
    fx = [p[0] for p in _pts(g.blue)]
    assert min(fx) == pytest.approx(cam.project(ANCHOR)[0], abs=1e-6)
    if az == 0.0:
        assert width < 1.0  # edge-on: a vertical line (NOT a billboard circle)
    if az == 45.0:
        assert 0.5 * (x1 - x0) < 0.85 * g.r_px
    if az == 90.0:
        # faces the camera: a circle (width == height == 2 r_px)
        assert width == pytest.approx(height, rel=0.04)


def test_blue_ring_is_not_a_billboard_in_side_view():
    """A south-level camera sees az=0 blue ring edge-on and az=90 face-on."""
    cam = _south_level()
    g0 = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=20.0)
    g90 = build_gizmo(ANCHOR, RADIUS, cam, az_deg=90.0, el_deg=20.0)
    x0a, x1a, _, _ = _bbox(g0.blue + g0.blue_back)
    x0b, x1b, _, _ = _bbox(g90.blue + g90.blue_back)
    assert (x1a - x0a) < 0.02 * g0.r_px
    assert (x1b - x0b) > 1.8 * g90.r_px
    # an east-level camera sees the az=0 ring face-on and the az=90 ring edge-on (rotated with az)
    cam_e = _east_level()
    e0 = build_gizmo(ANCHOR, RADIUS, cam_e, az_deg=0.0, el_deg=20.0)
    e90 = build_gizmo(ANCHOR, RADIUS, cam_e, az_deg=90.0, el_deg=20.0)
    # width along screen-right when looking west: screen right ≈ north (-Z)
    def span_z(g):
        pts = _pts(g.blue + g.blue_back)
        return max(p[0] for p in pts) - min(p[0] for p in pts)
    assert span_z(e0) > 1.8 * e0.r_px
    assert span_z(e90) < 0.02 * e90.r_px


def test_blue_ring_rotates_with_azimuth_around_up():
    """Changing az by Δ rotates the blue ring's plane normal by the same Δ about +Y."""
    cam = _south_elevated()
    g0 = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=10.0)
    g45 = build_gizmo(ANCHOR, RADIUS, cam, az_deg=45.0, el_deg=10.0)
    g90 = build_gizmo(ANCHOR, RADIUS, cam, az_deg=90.0, el_deg=10.0)
    n0, n45, n90 = g0.blue_normal, g45.blue_normal, g90.blue_normal
    assert n0 == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)
    assert n45 == pytest.approx((math.cos(math.radians(45.0)), 0.0, math.sin(math.radians(45.0))), abs=1e-9)
    assert n90 == pytest.approx((0.0, 0.0, 1.0), abs=1e-9)  # right of east = south
    # the blue ring always contains h(az) (el=0 handle) and Up (el=90 handle)
    for g in (g0, g45, g90):
        assert ag._dot(g.heading, g.blue_normal) == pytest.approx(0.0, abs=1e-9)
        assert abs(g.heading[1]) < 1e-12
    # the orange handle also rotates with az on the horizontal ring
    cx, cy = cam.project(ANCHOR)
    oh = [g.orange_handle for g in (g0, g45, g90)]
    assert len({(round(p[0], 2), round(p[1], 2)) for p in oh}) == 3


def test_orange_ring_stays_horizontal_and_projects_as_a_flat_ellipse():
    cam = _south_elevated()
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=30.0, el_deg=20.0)
    xs = [p[0] for p in _pts(g.orange)]
    ys = [p[1] for p in _pts(g.orange)]
    assert (max(xs) - min(xs)) == pytest.approx(2.0 * g.r_px, rel=0.03)  # horizontal diameter = 2 r_px
    assert 0.0 < (max(ys) - min(ys)) < 0.75 * (max(xs) - min(xs))  # seen from above: flattened ellipse


def test_gizmo_hides_when_anchor_behind_camera_or_too_small():
    cam = _south_level()
    behind = build_gizmo((0.0, 4.0, 40.0), RADIUS, cam, 0.0, 45.0)
    assert not behind.visible and not behind.interactive and behind.orange == [] and behind.blue == []
    far = build_gizmo((0.0, 4.0, -2000.0), RADIUS, cam, 0.0, 45.0)
    assert not far.visible


# ---------------------------------------------------------------------- hit testing
def test_hit_test_prefers_handles_and_uses_px_thresholds():
    cam = _south_elevated()
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=45.0)
    bx, by = g.blue_handle
    assert hit_test(g, bx, by) == "blue"
    assert hit_test(g, bx + HANDLE_HIT_PX - 1.0, by) == "blue"
    ox, oy = g.orange_handle
    assert hit_test(g, ox, oy) == "orange"
    assert hit_test(g, 40.0, 40.0) is None  # far outside: never steals clicks
    # a point on the blue ring far from both handles hits "blue" via the 14 px line threshold
    idx = 30 * 2  # mid front arc (ph ≈ 0), far from the el=45 handle
    far_blue = (g.blue[idx], g.blue[idx + 1])
    assert math.hypot(far_blue[0] - bx, far_blue[1] - by) > HANDLE_HIT_PX + RING_HIT_PX
    assert hit_test(g, far_blue[0] + 1.0, far_blue[1] + 1.0) in ("blue", "orange")
    hidden = build_gizmo((0.0, 4.0, 40.0), RADIUS, cam, 0.0, 45.0)
    assert hit_test(hidden, bx, by) is None


def test_dist_to_polyline_basic_geometry():
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    assert dist_to_polyline(5.0, 2.0, square) == pytest.approx(2.0)
    assert dist_to_polyline(-5.0, 5.0, square) == pytest.approx(5.0)
    assert dist_to_polyline(13.0, 5.0, square) == pytest.approx(3.0)
    assert dist_to_polyline(-3.0, 5.0, [(0.0, 5.0)]) == pytest.approx(3.0)
    assert dist_to_polyline(0.0, 0.0, []) == float("inf")
    # flat-list form (internal representation)
    assert dist_to_polyline(0.0, 5.0, [0.0, 0.0, 10.0, 0.0, 10.0, 10.0, 0.0, 10.0]) == pytest.approx(5.0)


# ---------------------------------------------------------------------- drag math
def test_drag_orange_ray_plane_intersection_gives_azimuth():
    cam = _south_elevated()
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=45.0)
    for want_az in (0.0, 30.0, 60.0, 135.0, 210.0, 300.0, 359.0):
        world = (
            ANCHOR[0] + RADIUS * math.sin(math.radians(want_az)),
            ANCHOR[1],
            ANCHOR[2] - RADIUS * math.cos(math.radians(want_az)),
        )
        px = cam.project(world)
        got = drag_orange(g, px[0], px[1], last_az=0.0)
        diff = abs(((got - want_az + 540.0) % 360.0) - 180.0)
        assert diff < 0.05, (want_az, got)


def test_drag_orange_crosses_zero_without_jumping():
    cam = _south_elevated()
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=359.0, el_deg=45.0)
    seq = []
    prev = 350.0
    for deg in (350.0, 356.0, 359.5, 0.5, 4.0, 10.0):
        world = (ANCHOR[0] + RADIUS * math.sin(math.radians(deg)), ANCHOR[1], ANCHOR[2] - RADIUS * math.cos(math.radians(deg)))
        px = cam.project(world)
        nxt = unwrap_azimuth(drag_orange(g, px[0], px[1], prev), prev)
        seq.append(nxt)
        prev = nxt
    assert all(b > a for a, b in zip(seq, seq[1:])), seq
    assert max(b - a for a, b in zip(seq, seq[1:])) < 10.0


def test_drag_orange_falls_back_to_nearest_point_when_view_is_horizontal():
    cam = _south_level()  # view direction nearly parallel to the horizontal ring plane
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=0.0, el_deg=45.0)
    # an east point on the ring projects to the right side of the ellipse (screen x = cx + r_px)
    pt = cam.project((ANCHOR[0] + RADIUS, ANCHOR[1], ANCHOR[2]))
    got = drag_orange(g, pt[0] - 1.0, pt[1] + 1.0, last_az=123.0)
    diff = abs(((got - 90.0 + 540.0) % 360.0) - 180.0)
    assert diff < 15.0, got


def test_drag_blue_projects_ray_onto_vertical_heading_plane():
    """Dragging the blue handle maps the ray hit on the vertical plane to elevation atan2(z, s)."""
    cam = _south_level()  # az=90 → plane faces this camera (plane normal = -Z)
    g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=90.0, el_deg=0.0)
    for want_el in (-60.0, -30.0, 0.0, 20.0, 45.0, 75.0, 89.0):
        world = (
            ANCHOR[0] + RADIUS * math.cos(math.radians(want_el)),
            ANCHOR[1] + RADIUS * math.sin(math.radians(want_el)),
            ANCHOR[2],
        )
        px = cam.project(world)
        got = drag_blue(g, px[0], px[1], last_az=90.0, last_el=0.0)
        assert got == pytest.approx(want_el, abs=0.05), want_el
    # up / down rays outside the ring still point at the pole angles nearest the previous θ
    cx, cy = cam.project(ANCHOR)
    assert drag_blue(g, cx, cy - 3.0 * g.r_px, 90.0, 0.0) == pytest.approx(90.0, abs=0.01)
    assert drag_blue(g, cx, cy + 3.0 * g.r_px, 90.0, 0.0) == pytest.approx(-90.0, abs=0.01)
    # dragging horizontally at centre height keeps elevation at 0
    assert drag_blue(g, cx + 0.5 * g.r_px, cy, 90.0, 0.0) == pytest.approx(0.0, abs=1e-6)
    # back-half hits keep their true 360° ring θ (135°) instead of clamping to 90°
    back_top = cam.project((ANCHOR[0] - RADIUS * 0.5, ANCHOR[1] + RADIUS * 0.5, ANCHOR[2]))
    assert drag_blue(g, back_top[0], back_top[1], 90.0, 0.0) == pytest.approx(135.0, abs=0.05)
    # dragging continuously past 90° around the full circle stays monotonic and un-clamped
    prev = 20.0
    seq = []
    for deg in (45.0, 75.0, 105.0, 135.0, 165.0, 195.0, 225.0, 255.0, 285.0, 315.0):
        world = (ANCHOR[0] + RADIUS * math.cos(math.radians(deg)), ANCHOR[1] + RADIUS * math.sin(math.radians(deg)), ANCHOR[2])
        px = cam.project(world)
        got = drag_blue(g, px[0], px[1], 90.0, prev)
        seq.append(got)
        prev = got
    assert seq == pytest.approx([45.0, 75.0, 105.0, 135.0, 165.0, 195.0, 225.0, 255.0, 285.0, 315.0], abs=0.1)
    assert all(b > a for a, b in zip(seq, seq[1:])), seq


def test_drag_blue_keeps_working_for_other_azimuths_and_degenerate_geometry():
    cam = _south_elevated()
    for az in (0.0, 45.0, 135.0, 270.0):
        g = build_gizmo(ANCHOR, RADIUS, cam, az_deg=az, el_deg=10.0)
        for want_el in (-40.0, 15.0, 55.0):
            world = (
                ANCHOR[0] + RADIUS * (math.cos(math.radians(want_el)) * math.sin(math.radians(az))),
                ANCHOR[1] + RADIUS * math.sin(math.radians(want_el)),
                ANCHOR[2] - RADIUS * (math.cos(math.radians(want_el)) * math.cos(math.radians(az))),
            )
            px = cam.project(world)
            got = drag_blue(g, px[0], px[1], last_az=az, last_el=10.0)
            assert got == pytest.approx(want_el, abs=0.1), (az, want_el, got)
    # no camera → keep last elevation
    assert drag_blue(GizmoGeometry(center=ANCHOR, r_px=0.0), 10.0, 37.0, 0.0, 37.0) == 37.0
    assert drag_blue(GizmoGeometry(center=ANCHOR, r_px=0.0), 10.0, 37.0, 0.0) == 0.0


def test_unwrap_azimuth_keeps_continuity_across_north():
    assert unwrap_azimuth(359.0, 1.0) == pytest.approx(-1.0)
    assert unwrap_azimuth(1.0, 359.0) == pytest.approx(361.0)
    assert unwrap_azimuth(10.0, 350.0) == pytest.approx(370.0)
    assert unwrap_azimuth(0.0, 0.0) == 0.0
    assert unwrap_azimuth(90.0, 0.0) == 90.0