"""Shared pytest setup for ``tools/pcwformats`` tests.

Run from the repository root with::

    py -m pytest tools/pcwformats/tests

The tests import ``pcwformats`` from the sibling ``tools`` directory (the same convention as the
CLI: ``PYTHONPATH=tools py -m pcwformats ...``) and keep all temporary output under pytest's
``tmp_path`` so the repository fixtures stay untouched.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def fixture_jno_xml(repo_root: Path) -> Path:
    return repo_root / "fixtures" / "jno" / "__new__.xml"


@pytest.fixture(scope="session")
def fixture_craft_path(repo_root: Path) -> Path:
    return repo_root / "fixtures" / "crafts" / "new.pcwcraft.json"


@pytest.fixture(scope="session")
def fixture_scenario_path(repo_root: Path) -> Path:
    return repo_root / "scenarios" / "new_benchmark.scenario.json"


@pytest.fixture(scope="session")
def headless_exe(repo_root: Path) -> Path:
    candidates = [
        repo_root / "target" / "release" / "pcw-headless.exe",
        repo_root / "target" / "release" / "pcw-headless",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]