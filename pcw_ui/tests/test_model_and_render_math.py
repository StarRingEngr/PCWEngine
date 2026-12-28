"""Pure-Python tests: package model, uid identity, visual layer, camera / picking math,
presentation primitives and controller formatting helpers.  No Qt / GUI required."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from pcw_ui.model import package as pkg_mod
from pcw_ui.model import visual
from pcw_ui.model.package import CraftPackage
from pcw_ui.render import primitives
from pcw_ui.render.camera import OrbitCamera
from pcw_ui.render.coordinates import LaunchSiteFrame
from pcw_ui.render.picking import build_pick_parts, pick_part
from pcw_ui.render.qt_scene import layout_metrics
from pcw_ui.render.scene_builder import build_scene_description
from pcw_ui.ui.controller import UiController


# ---------------------------------------------------------------------- package model
def test_default_package_prefers_native_fixture(repo_root):
    path, is_native = pkg_mod.default_package_path(repo_root)
    if (repo_root / "fixtures" / "crafts" / "new.pcwcraft.json").is_file():
        assert is_native is True
        assert path.name == "new.pcwcraft.json"
    else:
        assert is_native is False


def test_native_fixture_loads_as_pcw_craft_1(native_package_path):
    pkg = CraftPackage.from_file(native_package_path)
    assert pkg.format == "pcw.craft/1"
    assert pkg.origin == "native"
    doc = pkg.to_document(None, entity_id=1)
    assert doc.format == "pcw.craft/1"
    assert doc.source_kind == "native"
    assert doc.label == "New"
    assert len(doc.parts) == 5
    assert doc.uids_contiguous
    assert [p.uid for p in doc.parts] == [0, 1, 2, 3, 4]
    assert [p.def_id for p in doc.parts] == ["capsule_mk2", "parachute_canister", "fuel_tank_medium", "engine_chem_m2", "crew_member"]
    crew = doc.part_by_uid(4)
    assert crew is not None and crew.render is False
    assert len(doc.rendered_parts) == 4
    assert doc.stages, "native fixture carries stage metadata"
    # UI runs missions interactively: embedded scripted commands are never replayed.
    assert doc.to_scenario_dict().get("commands") == []


def test_legacy_scenario_still_supported(scenario_path):
    pkg = CraftPackage.from_file(scenario_path)
    doc = pkg.to_document(None, entity_id=1)
    assert doc.format == "scenario"
    assert doc.source_kind == "scenario"
    assert doc.label == "rocket_first_flight"
    assert len(doc.parts) == 3
    assert doc.uids_contiguous
    assert len(doc.rendered_parts) == 3


def test_same_def_two_instances_keep_distinct_uids(native_package_path):
    raw = json.loads(native_package_path.read_text(encoding="utf-8"))
    craft = raw["craft"]
    parts = craft["parts"] if "parts" in craft else craft.get("stack")
    assert isinstance(parts, list) and len(parts) >= 2
    mutated = copy.deepcopy(raw)
    c2 = mutated["craft"]
    p2 = c2["parts"] if "parts" in c2 else c2["stack"]
    # Clone part 0 (capsule_mk2) onto part 1's slot: same def, different instance.
    for key in ("uid", "def", "pos", "rot", "size", "render", "fill", "name"):
        if key in p2[0]:
            p2[1][key] = copy.deepcopy(p2[0][key])
    if "uid" in p2[1]:
        p2[1]["uid"] = 1
    pkg = CraftPackage.from_dict(mutated, path=native_package_path)
    doc = pkg.to_document(None, entity_id=1)
    uids = [p.uid for p in doc.parts]
    assert len(uids) == len(set(uids)) == len(doc.parts)
    assert uids == list(range(len(doc.parts)))
    defs = [p.def_id for p in doc.parts]
    assert defs.count("capsule_mk2") >= 2
    # Scene builder keeps both instances as separate nodes identified by uid.
    scene = build_scene_description(doc, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0))
    assert sorted(p.uid for p in scene.parts) == sorted(p.uid for p in doc.rendered_parts)
    assert len({p.uid for p in scene.parts}) == len(scene.parts)


def test_invalid_package_is_rejected_with_package_error():
    with pytest.raises(pkg_mod.PackageError):
        CraftPackage.from_dict({"format": "something/else"})


def test_external_xml_bridge_is_read_only(repo_root):
    import hashlib

    xml = repo_root / "fixtures" / "jno" / "__new__.xml"
    if not xml.is_file():
        pytest.skip("no external JNO fixture available")
    status = pkg_mod.pcwformats_status()
    assert status.get("available") is True, status
    digest = hashlib.sha256(xml.read_bytes()).hexdigest()
    mtime = xml.stat().st_mtime_ns
    pkg = CraftPackage.from_file(xml)
    assert pkg.origin == "external"
    doc = pkg.to_document(None, entity_id=1)
    assert doc.source_kind == "jno-xml"
    assert "外部导入" in doc.source_label and "临时桥接" in doc.source_label
    assert len(doc.parts) >= 1 and doc.uids_contiguous
    assert doc.to_scenario_dict().get("commands") == []
    # the bridge never writes back to the user's craft file
    assert hashlib.sha256(xml.read_bytes()).hexdigest() == digest
    assert xml.stat().st_mtime_ns == mtime


# ---------------------------------------------------------------------- visual layer
def test_visual_identity_covers_native_defs_and_fallbacks():
    assert visual.def_display_name("capsule_mk2") == "指令舱 Mk2"
    assert visual.def_display_name("made_up_part", "自定义件") == "自定义件"
    assert visual.role_label("tank") == "推进剂储罐"
    assert visual.role_color("engine").startswith("#")
    assert visual.role_icon("crew") == "crew"
    assert visual.asset_key_for("capsule_mk2", "command", "command") == "capsule_mk2"
    assert visual.asset_key_for("crew_member", "crew", "crew", renderable=False) == ""
    assert visual.asset_key_for("never_seen_tank", "tank", "fuel") == "generic_tank"
    style = visual.style_for("fuel_tank_medium")
    assert style.shape == "cylinder" and style.accent.startswith("#")


# ---------------------------------------------------------------------- layout metrics
@pytest.mark.parametrize("w,h,narrow,panel,topbar,dock", [
    (1280, 720, True, 280.0, 52.0, 76.0),
    (1366, 768, True, 280.0, 52.0, 76.0),
    (1600, 1000, False, 300.0, 56.0, 84.0),
    (1920, 1080, False, 300.0, 56.0, 84.0),
])
def test_layout_metrics_breakpoints(w, h, narrow, panel, topbar, dock):
    m = layout_metrics(w, h)
    assert bool(m["narrow"]) is narrow
    assert m["panelW"] == panel and m["topbarH"] == topbar and m["dockH"] == dock
    edge = m["edge"]
    assert m["insetLeft"] == edge + panel + 12.0
    assert m["insetTop"] == edge + topbar + 12.0
    assert m["panelY"] == edge + topbar + 10.0
    assert m["insetBottom"] == m["dockBottom"] + dock + 14.0
    # camera viewport must stay positive on the smallest supported window
    assert m["insetLeft"] * 2 < w and m["insetTop"] + m["insetBottom"] < h


# ---------------------------------------------------------------------- scene + camera + picking
@pytest.fixture(scope="module")
def native_scene(native_package_path):
    doc = CraftPackage.from_file(native_package_path).to_document(None, entity_id=1)
    frame = LaunchSiteFrame.from_scenario(doc.scenario, 0)
    pos = frame.physical_position_to_render((0.0, 0.0, 0.0))
    quat = frame.rocket_quat_from_attitude(frame.initial_attitude)
    scene = build_scene_description(doc, pos, quat)
    return doc, frame, scene


def test_scene_description_from_native_document(native_scene):
    doc, _frame, scene = native_scene
    assert scene.rendered_uid_list == [p.uid for p in doc.rendered_parts]
    assert scene.part_count_total == len(doc.parts) == 5
    assert scene.height > 5.0 and scene.radius > 0.5
    assert scene.nozzle_y < 0.0 < scene.height
    # ground sits below the pad deck; tower is offset from the rocket axis
    assert scene.ground_y < scene.pad_top_y
    assert abs(scene.tower_position[0]) > 1.0
    # every rendered node carries a uid and a non-empty asset identity/url
    for p in scene.parts:
        assert isinstance(p.uid, int) and p.uid >= 0
        assert p.asset_url.startswith("file:///")
        assert p.size[0] > 0 and p.size[1] > 0 and p.size[2] > 0


def test_orbit_camera_projects_and_picks_uid(native_scene):
    _doc, _frame, scene = native_scene
    w, h = 1600, 1000
    m = layout_metrics(w, h)
    cam = OrbitCamera()
    cam.configure(scene, w, h, [m["insetLeft"], m["insetRight"], m["insetTop"], m["insetBottom"]])
    cam.update(0.0, scene.initial_position, scene.initial_rotation, immediate=True)
    pose = cam.pose(with_shake=False)
    cam_pos = (pose.position[0], pose.position[1], pose.position[2])
    assert cam_pos[1] > scene.ground_y
    info = cam.info()
    assert info["distance_m"] > 5.0

    pick_parts = build_pick_parts(scene, scene.initial_position, scene.initial_rotation)
    assert sorted(p.uid for p in pick_parts) == scene.rendered_uid_list

    picked = set()
    for part in scene.parts:
        wp = (scene.initial_position[0] + part.position[0], scene.initial_position[1] + part.position[1], scene.initial_position[2] + part.position[2])
        pix = cam.project(wp, pose)
        assert pix is not None, f"part uid {part.uid} should be on screen in the hero shot"
        sx, sy = pix
        # the projected centre lies inside the free viewport between panels
        assert m["insetLeft"] * 0.5 < sx < w - m["insetLeft"] * 0.5
        origin, direction = cam.ray_from_screen(sx, sy, pose)
        hit = pick_part(pick_parts, origin, direction)
        assert hit is not None, f"ray through uid {part.uid} should hit the rocket"
        picked.add(hit.uid)
    # every rendered uid can be hit from its own projected centre
    assert picked == set(scene.rendered_uid_list)

    # orbit keeps the target and zooms change distance
    d0 = cam.info()["distance_m"]
    cam.zoom(3.0)  # positive steps = zoom in
    cam.update(0.0, scene.initial_position, scene.initial_rotation, immediate=True)
    assert cam.info()["distance_m"] < d0
    cam.reset(snap=True)
    cam.update(0.0, scene.initial_position, scene.initial_rotation, immediate=True)
    assert abs(cam.info()["distance_m"] - d0) < 1e-3


# ---------------------------------------------------------------------- presentation primitives
def test_primitives_shape_tables(native_scene):
    _doc, _frame, scene = native_scene
    kinds = {"box", "cyl", "cone", "sphere", "rect"}
    for part in scene.parts:
        shapes = primitives.part_shapes(part)
        assert isinstance(shapes, list) and len(shapes) >= 2, f"uid {part.uid} ({part.def_id}) needs a readable silhouette"
        for s in shapes:
            assert s["k"] in kinds
            assert len(s["p"]) == 3 and len(s["r"]) == 3 and len(s["s"]) == 3
            assert all(v > 0 for v in s["s"]), s
            assert isinstance(s["c"], str) and s["c"].startswith("#")
    adapter_shapes = primitives.adapter_shapes(scene.adapters[0]) if scene.adapters else []
    for s in adapter_shapes:
        assert s["k"] in kinds and len(s["s"]) == 3

    payload = primitives.site_payload(scene)
    assert set(payload.keys()) >= {"ground", "pad", "tower"}
    for group in ("ground", "pad", "tower"):
        assert len(payload[group]) >= 4, group
        for s in payload[group]:
            assert s["k"] in kinds
            assert len(s["p"]) == 3 and all(math.isfinite(v) for v in s["p"])
            assert all(v > 0 for v in s["s"])
    # payload is JSON-serialisable for the QML bridge
    json.dumps(payload)


# ---------------------------------------------------------------------- controller helpers
def test_summary_fallback_when_core_lacks_craft_analysis(native_package_path):
    from pcw_ui.model.catalog import EngineSpec, PartCatalog, PartDef, ResourceDef, Vec3

    doc = CraftPackage.from_file(native_package_path).to_document(None, entity_id=1)
    # Local catalog mirroring the core's part manifest shape (used only when core lacks craft_analysis).
    def _def_for(part) -> PartDef:
        res = {}
        eng = None
        if part.def_id.startswith("fuel_tank"):
            res["propellant"] = ResourceDef(capacity=6048.0, density=1.0, fill=1.0)
        if part.def_id.startswith("engine"):
            eng = EngineSpec(kind="chem", name=part.def_id, thrust_vac=156000.0, isp_vac=310.0)
        dry = {"capsule_mk2": 1000.0, "fuel_tank_medium": 550.0, "engine_chem_m2": 780.0}.get(part.def_id, 80.0)
        return PartDef(id=part.def_id, name=part.def_id, category=part.category, dry_mass=dry, size=Vec3(1.0, 1.0, 1.0), resources=res, engine=eng)

    cat = PartCatalog([_def_for(p) for p in doc.parts])

    class _Sig:
        def emit(self):
            pass

    fake = SimpleNamespace(
        _document=doc,
        _catalog=cat,
        _analysis=None,
        _summary={},
        _scene=None,
        _doc_label="",
        _doc_source_chip="",
        _doc_spec_line="",
        _refresh_selected_detail=lambda: None,
        summaryChanged=_Sig(),
    )
    UiController._refresh_summary(fake)
    s = fake._summary
    assert s["sourceNote"].startswith("本地估算")
    assert s["sourceNote"] == "本地估算（核心未提供 craft_analysis）"
    assert s["wetMass"] > 0.0 and s["dryMass"] > 0.0
    assert s["thrust"] > 0.0
    assert "Δv 真空" in s["factsLine"]
    # doc header stays a single compact line (format · N parts · wet mass)
    UiController._refresh_doc_header(fake)
    assert fake._doc_spec_line.startswith("pcw.craft/1 · 5 件")
    assert "湿重" in fake._doc_spec_line and "\n" not in fake._doc_spec_line
    assert fake._doc_source_chip
    assert fake._doc_label == "New"