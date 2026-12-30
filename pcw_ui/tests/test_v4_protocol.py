"""v4 protocol contracts: catalog/new/edit ops, rollback, warnings, undo/redo/save and real core."""
from __future__ import annotations

from pathlib import Path
import json
import pytest

from pcw_ui.design.craft_client import CraftServeError
from pcw_ui.v4.craft_protocol import V4CraftServeClient, locate_headless
from pcw_ui.v4.mock_core import MockCraftServeClient, mock_catalog, MockFlightRuntime


def _engine(analysis):
    return next(p for p in analysis["parts"] if p.get("def") == "engine_kerolox_liquid")


def test_catalog_only_three_mvp_visible():
    cat = mock_catalog()
    vis = [p for p in cat["parts"] if p.get("mvp_visible")]
    assert sorted(p["id"] for p in vis) == ["ctrl_uncrewed", "engine_kerolox_liquid", "tank_steel_kerolox"]
    assert all(p.get("mvp_visible") is False for p in cat["parts"] if p["id"] not in {q["id"] for q in vis})
    # property schema is data driven for the engine (at least max gimbal + nozzle length)
    eng = next(p for p in vis if p["id"] == "engine_kerolox_liquid")
    keys = {s["key"] for s in eng.get("property_schema", []) if s.get("editable")}
    assert {"max_gimbal_deg", "nozzle_length_m"} <= keys


def test_mock_full_design_flow_rollback_warning_and_save(tmp_path: Path):
    c = MockCraftServeClient()
    assert c.start()
    try:
        cat = c.catalog()
        assert any(p.get("mvp_visible") for p in cat["catalog"]["parts"])
        r = c.new("ctrl_uncrewed")
        assert [p["def"] for p in r["analysis"]["parts"]] == ["ctrl_uncrewed"]
        # add tank with a deliberately smaller radius than parent (mismatch allowed, warning only)
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"},
                       geometry={"r_bottom_m": 0.6, "r_top_m": 0.6, "height_m": 3.0})
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        assert tank["r_bottom_m"] == pytest.approx(0.6)
        assert any("radius" in str(w).lower() for w in (r.get("validation") or {}).get("warnings", []))
        rev = r["revision"]
        # out-of-range geometry fails, leaves revision and state untouched
        with pytest.raises(CraftServeError) as ei:
            c.set_geometry(tank["uid"], r_bottom_m=99.0)
        assert ei.value.code == "invalid_geometry"
        assert c.revision == rev
        # v5: tank top attached -> radius editable (warning only), but length cannot extend through occupied top.
        r_w = c.set_geometry(tank["uid"], r_top_m=0.9, auto_resize=False)
        assert next(p for p in r_w["analysis"]["parts"] if p["uid"] == tank["uid"])["r_top_m"] == pytest.approx(0.9)
        assert r_w.get("warnings")
        rev = c.revision
        with pytest.raises(CraftServeError) as ei_occ:
            c.set_geometry(tank["uid"], height_m=4.0, extend_end="top")
        assert ei_occ.value.code == "node_occupied"
        assert c.revision == rev
        # valid geometry change on the free end updates analysis masses
        dry0 = r["analysis"]["dry_mass_kg"]
        r = c.set_geometry(tank["uid"], r_bottom_m=0.8, height_m=4.0, extend_end="bottom")
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        assert tank["height_m"] == pytest.approx(4.0)
        assert tank["r_top_m"] == pytest.approx(0.9)
        assert r["analysis"]["dry_mass_kg"] != pytest.approx(dry0)
        # add engine and verify it is not parametric
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        eng = _engine(r["analysis"])
        with pytest.raises(CraftServeError) as ei2:
            c.set_geometry(eng["uid"], height_m=2.0)
        assert ei2.value.code == "not_parametric"
        # property edits change appearance geometry and analysis
        eg0 = eng["engine_geometry"]
        dry_e0 = r["analysis"]["dry_mass_kg"]
        r = c.set_property(eng["uid"], "max_gimbal_deg", 6.0)
        assert _engine(r["analysis"]).get("properties", {}).get("max_gimbal_deg") == pytest.approx(6.0)
        r = c.set_property(eng["uid"], "nozzle_length_m", 1.0)
        eng = _engine(r["analysis"])
        assert eng["engine_geometry"]["nozzle_length_m"] == pytest.approx(1.0)
        assert eng["engine_geometry"]["nozzle_length_m"] != pytest.approx(eg0["nozzle_length_m"])
        assert r["analysis"]["dry_mass_kg"] != pytest.approx(dry_e0)
        # undo / redo
        r_u = c.undo()
        assert _engine(r_u["analysis"])["engine_geometry"]["nozzle_length_m"] == pytest.approx(eg0["nozzle_length_m"])
        r_r = c.redo()
        assert _engine(r_r["analysis"])["engine_geometry"]["nozzle_length_m"] == pytest.approx(1.0)
        # stage plan
        r = c.set_stage_plan([{"stage": 1, "actions": [{"type": "ignite_engines", "uids": [eng["uid"]]}]}])
        assert r["analysis"].get("stages")
        # save to native package and reopen in a fresh client
        out = tmp_path / "saved_v4.pcwcraft.json"
        r = c.save_as(out)
        assert out.is_file() and r.get("ok", True)
        doc = json.loads(out.read_text(encoding="utf-8"))
        assert doc["format"] == "pcw.craft/1"
        c.close()
        c2 = MockCraftServeClient()
        assert c2.start()
        try:
            r2 = c2.open_path(out)
            assert len(r2["analysis"]["parts"]) == 3
        finally:
            c2.close()
    finally:
        c.close()


def test_mock_move_remove_and_cascade_confirmation():
    c = MockCraftServeClient()
    c.start()
    try:
        c.new("ctrl_uncrewed")
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        eng = _engine(r["analysis"])
        # v5 default remove deletes only the middle part; child remains as a free assembly root
        r = c.remove_part(tank["uid"])
        assert any(p["uid"] == eng["uid"] for p in r["analysis"]["parts"])
        assert any(not a["primary"] for a in r["analysis"]["assemblies"])
        # restore via undo then verify cascade delete removes the subtree
        r = c.undo()
        assert any(p["uid"] == tank["uid"] for p in r["analysis"]["parts"])
        r = c.remove_part(tank["uid"], cascade=True)
        assert not any(p["uid"] in (tank["uid"], eng["uid"]) for p in r["analysis"]["parts"])
    finally:
        c.close()


def test_mock_flight_runtime_no_auto_engine_shutdown_on_ground():
    c = MockCraftServeClient()
    c.start()
    c.new("ctrl_uncrewed")
    c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"})
    tank = next(p for p in c.analysis["parts"] if p["def"] == "tank_steel_kerolox")
    c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
    doc = c.document
    c.close()
    rt = MockFlightRuntime(doc)
    rt.ignite_next_stage()
    rt.set_throttle(0.8)
    rt.mock_set_altitude(0.0)
    rt.advance(0.2)
    d = rt.derived()
    assert d["engines"][0]["active"] is True
    assert d["engines"][0]["throttle"] == pytest.approx(0.8, abs=0.05)
    assert rt.derived().get("crashed") in (True, False)  # UI must not flip states itself


@pytest.mark.skipif(locate_headless() is None, reason="pcw-headless v4 binary not available")
def test_real_core_catalog_new_edit_and_open_mvp(tmp_path: Path):
    exe = locate_headless()
    c = V4CraftServeClient(exe)
    assert c.start()
    try:
        cat = c.catalog()
        vis = [p for p in cat["catalog"]["parts"] if p.get("mvp_visible")]
        assert sorted(p["id"] for p in vis) == ["ctrl_uncrewed", "engine_kerolox_liquid", "tank_steel_kerolox"]
        r = c.new("ctrl_uncrewed")
        assert r["analysis"]["parts"][0]["def"] == "ctrl_uncrewed"
        r = c.add_part("tank_steel_kerolox", attach_to={"uid": 0, "node": "bottom"},
                       geometry={"r_bottom_m": 0.6, "r_top_m": 0.6, "height_m": 3.0})
        tank = next(p for p in r["analysis"]["parts"] if p["def"] == "tank_steel_kerolox")
        assert tank["r_bottom_m"] == pytest.approx(0.6)
        rev = r["revision"]
        with pytest.raises(CraftServeError) as ei:
            c.set_geometry(tank["uid"], height_m=99.0)
        assert ei.value.code == "invalid_geometry"
        assert c.revision == rev
        r = c.add_part("engine_kerolox_liquid", attach_to={"uid": tank["uid"], "node": "bottom"})
        eng = _engine(r["analysis"])
        with pytest.raises(CraftServeError) as ei2:
            c.set_geometry(eng["uid"], height_m=2.0)
        assert ei2.value.code in ("not_parametric", "geometry_not_editable")
        l0 = eng["engine_geometry"]["nozzle_length_m"]
        r = c.set_property(eng["uid"], "nozzle_length_m", l0 + 0.1)
        eng2 = _engine(r["analysis"])
        assert eng2["engine_geometry"]["nozzle_length_m"] == pytest.approx(l0 + 0.1, abs=0.02)
        out = tmp_path / "real_saved.pcwcraft.json"
        c.save_as(out)
        assert out.is_file()
        # open the core fixture read-only
        fixture = Path(__file__).resolve().parents[2] / "fixtures" / "crafts" / "mvp_v4.pcwcraft.json"
        if fixture.is_file():
            r_open = c.open(fixture)
            assert len(r_open["analysis"]["parts"]) == 3
    finally:
        c.close()