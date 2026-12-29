import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pcw_ui.engine.locate import locate_engine_exe  # noqa: E402


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def native_package_path(repo_root: Path) -> Path:
    path = repo_root / "fixtures" / "crafts" / "new.pcwcraft.json"
    if not path.is_file():
        pytest.skip("native fixture fixture/crafts/new.pcwcraft.json is missing")
    return path


@pytest.fixture(scope="session")
def scenario_path(repo_root: Path) -> Path:
    return repo_root / "scenarios" / "rocket_first_flight.json"


@pytest.fixture(scope="session")
def engine_exe(repo_root: Path) -> Path:
    try:
        return locate_engine_exe(None, repo_root)
    except FileNotFoundError as exc:
        pytest.skip(str(exc))