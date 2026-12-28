import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pcw_ui.ui.controller import locate_engine_exe  # noqa: E402


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def scenario_path(repo_root: Path) -> Path:
    return repo_root / "scenarios" / "rocket_first_flight.json"


@pytest.fixture(scope="session")
def engine_exe(repo_root: Path) -> Path:
    try:
        return locate_engine_exe(None, repo_root)
    except FileNotFoundError as exc:
        pytest.skip(str(exc))


@pytest.fixture(scope="session")
def live_catalog(engine_exe: Path, scenario_path: Path):
    from pcw_ui.engine.client import EngineConnection

    with EngineConnection(engine_exe, scenario_path, source="human:pcw_ui") as conn:
        hello = conn.hello(client="pcw_ui_tests")
        catalog = conn.part_catalog()
        yield {"hello": hello, "catalog": catalog}