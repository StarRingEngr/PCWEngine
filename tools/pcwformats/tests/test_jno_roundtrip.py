"""JNO round-trip export, edit protection and JNO-directory guard tests."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from pcwformats import PcwFormatError, export_jno_xml, load_package, validate_package


def test_unmodified_import_exports_identical_text(
    fixture_craft_path: Path, fixture_jno_xml: Path, tmp_path: Path
) -> None:
    pkg = load_package(fixture_craft_path)
    out = tmp_path / "roundtrip.xml"
    export_jno_xml(pkg, out)
    expected = fixture_jno_xml.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    assert out.read_bytes() == expected
    # Export never alters the validated package content except appending a diagnostic warning.
    assert validate_package(pkg) == []
    assert any("lossless_roundtrip" in w for w in pkg["craft"]["source_meta"]["export_warnings"])
    # A second export is idempotent and does not duplicate the diagnostic warning.
    export_jno_xml(pkg, out)
    assert out.read_bytes() == expected
    assert pkg["craft"]["source_meta"]["export_warnings"].count(
        "lossless_roundtrip: original XML emitted unmodified"
    ) == 1


def test_export_accepts_package_path(fixture_craft_path: Path, fixture_jno_xml: Path, tmp_path: Path) -> None:
    out = tmp_path / "nested" / "roundtrip.xml"
    export_jno_xml(fixture_craft_path, out)
    expected = fixture_jno_xml.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    assert out.read_bytes() == expected


def test_reexport_reimport_key_craft_structure_is_equivalent(
    fixture_craft_path: Path, fixture_jno_xml: Path, tmp_path: Path
) -> None:
    from pcwformats import compile_jno_xml, load_package

    original = load_package(fixture_craft_path)
    original_meta = dict(original["craft"]["source_meta"])
    original_meta.pop("export_warnings", None)  # exporter adds an in-memory diagnostic only
    # Keep the same basename so filename-derived scenario name/description remain identical.
    out = tmp_path / "__new__.xml"
    export_jno_xml(original, out)
    reimported = compile_jno_xml(out)
    assert validate_package(reimported) == []
    assert {k: v for k, v in reimported["craft"].items() if k != "source_meta"} == {
        k: v for k, v in original["craft"].items() if k != "source_meta"
    }
    assert reimported["craft"]["source_meta"] == original_meta
    assert reimported["scenario"] == original["scenario"]


def test_export_refuses_modified_craft(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    pkg["craft"]["parts"][0]["name"] = "Edited Capsule"
    assert validate_package(pkg) == []
    out = tmp_path / "should_not_exist.xml"
    with pytest.raises(PcwFormatError) as ei:
        export_jno_xml(pkg, out)
    assert "modified" in str(ei.value).lower()
    assert not out.exists()


def test_export_refuses_structural_edit_to_parts(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    pkg["craft"]["parts"][0]["size"][0] = 2.1
    # Bounds staying stale still validates only after update; adjust bounds to keep package valid.
    pkg["craft"]["bounds_min"][0] = -1.05
    pkg["craft"]["bounds_max"][0] = 1.05
    assert validate_package(pkg) == []
    with pytest.raises(PcwFormatError):
        export_jno_xml(pkg, tmp_path / "edited.xml")


def test_export_refuses_native_or_scenario_origin(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    native = copy.deepcopy(pkg)
    native["craft"]["source"] = {"kind": "native", "adapter": "native", "file": "handmade", "version": 1}
    native["craft"]["source_meta"] = {}
    assert validate_package(native) == []
    with pytest.raises(PcwFormatError) as ei:
        export_jno_xml(native, tmp_path / "native.xml")
    assert "jno-xml" in str(ei.value)
    assert not (tmp_path / "native.xml").exists()


def test_export_refuses_missing_raw_xml(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    meta = pkg["craft"]["source_meta"]
    meta["raw_xml"] = ""
    with pytest.raises(PcwFormatError):
        export_jno_xml(pkg, tmp_path / "no_raw.xml")


def test_export_refuses_invalid_package(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    pkg["format"] = "other"
    with pytest.raises(PcwFormatError) as ei:
        export_jno_xml(pkg, tmp_path / "invalid.xml")
    assert "invalid" in str(ei.value).lower()


def test_export_guard_blocks_craftdesigns_anywhere_in_path(fixture_craft_path: Path, tmp_path: Path) -> None:
    pkg = load_package(fixture_craft_path)
    for rel in ["CraftDesigns/out.xml", "sub/craftdesigns/deep/out.xml", "CRAFTDESIGNS/out.xml"]:
        out = tmp_path / rel
        with pytest.raises(PcwFormatError) as ei:
            export_jno_xml(pkg, out)
        assert "CraftDesigns" in str(ei.value)
        assert not out.exists()