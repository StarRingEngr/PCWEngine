"""CLI, coverage scan and optional end-to-end benchmark tests for ``pcwformats``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pcwformats.__main__ import main
from pcwformats.jno.coverage import render_coverage_markdown, scan_jno_dir

SYNTHETIC_XML = """<?xml version="1.0" encoding="utf-8"?>
<Craft name="Coverage Synth" xmlVersion="15">
  <Assembly>
    <Parts>
      <Part id="0" partType="CommandPod4" position="0,0,0" rootPart="true" />
      <Part id="1" partType="Strut1" position="0,1,0" />
      <Part id="2" partType="AlienWidget" position="0,2,0" />
    </Parts>
    <Connections>
      <Connection partA="1" partB="0" attachPointsA="0" attachPointsB="0" />
      <Connection partA="2" partB="1" attachPointsA="0" attachPointsB="0" />
    </Connections>
    <Bodies>
      <Body id="1" partIds="0,1,2" mass="30" />
    </Bodies>
  </Assembly>
</Craft>
"""


def test_cli_compile_validate_inspect_export_scenario_roundtrip(
    fixture_jno_xml: Path, fixture_craft_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pkg_path = tmp_path / "out.pcwcraft.json"
    assert main(["compile", str(fixture_jno_xml), "-o", str(pkg_path)]) == 0
    out = capsys.readouterr().out
    assert "5 parts" in out
    assert pkg_path.read_text(encoding="utf-8") == fixture_craft_path.read_text(encoding="utf-8")

    assert main(["validate", str(pkg_path)]) == 0
    assert "OK:" in capsys.readouterr().out

    assert main(["inspect", str(pkg_path)]) == 0
    inspected = json.loads(capsys.readouterr().out)
    assert inspected["part_count"] == 5
    assert inspected["wet_mass_kg"] == pytest.approx(8475.0, abs=1e-6)
    assert inspected["dry_mass_kg"] == pytest.approx(2075.0, abs=1e-6)
    assert inspected["total_thrust_vac_n"] == pytest.approx(130000.0, abs=1e-6)
    assert inspected["total_thrust_sl_n"] == pytest.approx(120800.497794, abs=1e-3)
    assert inspected["validation_errors"] == []

    xml_out = tmp_path / "roundtrip.xml"
    assert main(["export", str(pkg_path), "-o", str(xml_out)]) == 0
    expected_xml = fixture_jno_xml.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    assert xml_out.read_bytes() == expected_xml

    scen_out = tmp_path / "scenario.json"
    assert main(["scenario", str(pkg_path), "-o", str(scen_out)]) == 0
    assert json.loads(scen_out.read_text(encoding="utf-8")) == json.loads(pkg_path.read_text(encoding="utf-8"))["scenario"]


def test_cli_error_paths(fixture_jno_xml: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = str(tmp_path / "does_not_exist.xml")
    assert main(["compile", missing, "-o", str(tmp_path / "x.json")]) == 1
    assert "error:" in capsys.readouterr().err

    bad_xml = tmp_path / "bad.xml"
    bad_xml.write_text("<broken", encoding="utf-8")
    assert main(["compile", str(bad_xml), "-o", str(tmp_path / "y.json")]) == 1
    assert "error:" in capsys.readouterr().err

    invalid_pkg = tmp_path / "invalid.pcwcraft.json"
    invalid_pkg.write_text('{"format": "nope"}', encoding="utf-8")
    assert main(["validate", str(invalid_pkg)]) == 1
    err = capsys.readouterr().err
    assert "INVALID" in err or "invalid pcw.craft/1 package" in err

    # Export into a CraftDesigns path is refused with a friendly error.
    pkg_path = tmp_path / "valid.pcwcraft.json"
    assert main(["compile", str(fixture_jno_xml), "-o", str(pkg_path)]) == 0
    capsys.readouterr()
    assert main(["export", str(pkg_path), "-o", str(tmp_path / "CraftDesigns" / "x.xml")]) == 1
    assert "CraftDesigns" in capsys.readouterr().err


def test_cli_coverage_on_temp_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good_dir = tmp_path / "good"
    good_dir.mkdir()
    (good_dir / "synth.xml").write_text(SYNTHETIC_XML, encoding="utf-8")
    report_path = tmp_path / "reports" / "coverage.json"
    md_path = tmp_path / "reports" / "coverage.md"
    assert main(["coverage", str(good_dir), "-o", str(report_path), "--markdown", str(md_path)]) == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["files_total"] == 1
    assert report["files_parsed_ok"] == 1
    assert report["files_failed"] == 0
    assert report["total_parts"] == 3
    assert report["supported_parts"] == 1
    assert report["placeholder_parts"] == 2
    assert report["part_types"]["Strut1"]["supported"] is False
    assert report["part_types"]["AlienWidget"]["supported"] is False
    assert report["files"][0]["ok"] is True
    assert report["files"][0]["warning_count"] >= 1
    md = md_path.read_text(encoding="utf-8")
    assert "覆盖度报告" in md
    assert "205" not in md
    assert "AlienWidget" in md

    # Add one malformed file: scan must not crash and must count the failure.
    (good_dir / "broken.xml").write_text("<Craft", encoding="utf-8")
    bad_report_path = tmp_path / "reports" / "bad.json"
    assert main(["coverage", str(good_dir), "-o", str(bad_report_path)]) == 2
    bad = json.loads(bad_report_path.read_text(encoding="utf-8"))
    assert bad["files_total"] == 2
    assert bad["files_parsed_ok"] == 1
    assert bad["files_failed"] == 1
    assert bad["failures"][0]["file"] == "broken.xml"
    assert "失败" in render_coverage_markdown(bad)


def test_cli_runs_as_module_subprocess(repo_root: Path, fixture_jno_xml: Path, tmp_path: Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root / "tools") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "pcwformats", "validate", str(repo_root / "fixtures" / "crafts" / "new.pcwcraft.json")],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "OK:" in proc.stdout
    help_proc = subprocess.run(
        [sys.executable, "-m", "pcwformats", "--help"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert help_proc.returncode == 0
    for cmd in ("compile", "inspect", "validate", "export", "coverage", "scenario", "benchmark"):
        assert cmd in help_proc.stdout


def test_coverage_scan_of_external_jno_corpus_if_available() -> None:
    corpus = Path(
        r"C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns"
    )
    if not corpus.is_dir():
        pytest.skip("local JNO CraftDesigns corpus not present")
    files = sorted(corpus.rglob("*.xml"))
    if len(files) < 205:
        pytest.skip(f"corpus has only {len(files)} files (expected the 205-file benchmark corpus)")
    report = scan_jno_dir(corpus)
    assert report["files_total"] == len(files)
    assert report["files_failed"] == 0, report["failures"]
    assert report["files_parsed_ok"] == len(files)
    assert report["total_parts"] > 10000
    assert report["supported_parts"] > 0 and report["placeholder_parts"] > 0
    assert len(report["part_types"]) >= 60
    assert report["files"][0]["warnings"] is not None


def test_benchmark_end_to_end_when_release_headless_exists(
    repo_root: Path, fixture_craft_path: Path, headless_exe: Path, tmp_path: Path
) -> None:
    if not headless_exe.is_file():
        pytest.skip(f"release pcw-headless binary not built: {headless_exe}")
    from pcwformats.benchmark import render_benchmark_markdown, run_benchmark

    result = run_benchmark(fixture_craft_path, headless_exe)
    assert result["checks"], "benchmark must return checks"
    failed = [name for name, ok in result["checks"].items() if not ok]
    assert failed == [], f"failed benchmark checks: {failed}"
    summary = result["summary"]
    assert summary["wet_mass_kg"] >= 8400.0
    assert summary["total_thrust_vac_n"] >= 120000.0
    assert 1.4 <= summary["twr_sea_level"] <= 1.6
    assert summary["altitude_gain_m"] > 300.0
    assert summary["altitude_gain_m"] > 100.0
    assert summary["propellant_consumed_kg"] == pytest.approx(summary["expected_consumed_kg"], rel=0.02)
    assert summary["cutoff_vertical_speed_after_1s_m_s"] < summary["vertical_speed_30s_m_s"]
    assert summary["stage1_vertical_speed_after_1s_m_s"] < 0.9 * summary["cutoff_vertical_speed_after_1s_m_s"]
    assert len(result["nozzle_table"]) == 6
    assert result["nozzle_table"][0]["thrust_n"] == pytest.approx(120800.497794, abs=1e-3)
    assert result["nozzle_table"][-1]["thrust_n"] == pytest.approx(130000.0, abs=1e-6)
    md = render_benchmark_markdown(result)
    assert "基准实测报告" in md
    assert "1801" in md or "altitude" in md.lower() or "高度" in md


def test_benchmark_cli_writes_json_and_markdown(
    repo_root: Path, fixture_craft_path: Path, headless_exe: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if not headless_exe.is_file():
        pytest.skip(f"release pcw-headless binary not built: {headless_exe}")
    out_json = tmp_path / "bench.json"
    out_md = tmp_path / "bench.md"
    rc = main(
        [
            "benchmark",
            str(fixture_craft_path),
            "--headless",
            str(headless_exe),
            "-o",
            str(out_json),
            "--markdown",
            str(out_md),
        ]
    )
    assert rc == 0, capsys.readouterr().err
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["checks"]["altitude_gain_gt_300m"] is True
    assert out_md.read_text(encoding="utf-8").startswith("# `__new__.xml`")