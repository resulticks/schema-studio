import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))
from studio_helpers import EXAMPLES, free_port  # noqa: E402


@pytest.fixture()
def dbs(tmp_path):
    """Copies of the sample hospital (SQLite) and card platform (DuckDB) databases."""
    out = {}
    for name in ("hospital.db", "card_platform.duckdb"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
        out[name.split(".")[0]] = tmp_path / name
    return out


@pytest.fixture()
def crm():
    from studio import demo_crm
    with demo_crm.Server(free_port()) as server:
        yield server


@pytest.fixture()
def studio_env(tmp_path, monkeypatch):
    for key in ("SCHEMA_EXTRACTOR_DATA_DIR", "SCHEMA_EXTRACTOR_OUTPUT_DIR", "DOCGEN_OUTPUT_DIR", "DOCGEN_CACHE_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("STUDIO_DATA_DIR", str(tmp_path / "studio"))
    return {**os.environ, "STUDIO_DATA_DIR": str(tmp_path / "studio")}
