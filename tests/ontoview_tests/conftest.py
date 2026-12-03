import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(Path(__file__).parent))
SAMPLE = ROOT / "examples" / "ontoview" / "cdp_hospital_sample.ttl"


@pytest.fixture(scope="session")
def model():
    from ontoview.loader import load_paths
    from ontoview.model import build_model
    return build_model(*load_paths([SAMPLE]))


@pytest.fixture
def uri():
    return lambda q: {"hc": "https://example.org/cdp/healthcare#", "cdp": "https://example.org/cdp#",
                      "fhir": "http://hl7.org/fhir/"}[q.split(":")[0]] + q.split(":")[1]
