"""Shared helpers for the Studio tests."""
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples" / "studio"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port

def build_project(post, put, patch, dbs, crm, name="Demo Group landscape"):
    """A four-source project (SQLite, DuckDB, Salesforce, HubSpot) with some curated descriptions."""
    from studio import demo_crm as fakes
    pid = post("/v1/projects", {"name": name, "description": "hospital, card platform and CRM"})["id"]
    sources = {
        "hospital": ({"source_type": "sqlite", "database": str(dbs["hospital"])},
                     ["main.patients", "main.admissions", "main.doctors", "main.departments", "main.bills"]),
        "cards": ({"source_type": "duckdb", "database": str(dbs["card_platform"])}, None),
        "sfdc": ({"source_type": "salesforce", "host": crm.base, "client_id": fakes.CLIENT_ID,
                  "client_secret": fakes.CLIENT_SECRET}, ["Account", "Contact", "Opportunity"]),
        "hubspot": ({"source_type": "hubspot", "host": crm.base, "token": fakes.HS_TOKEN},
                    ["contacts", "companies", "deals"]),
    }
    for src, (conn, tables) in sources.items():
        put(f"/v1/projects/{pid}/sources/{src}", {"connection": conn})
        if tables:
            put(f"/v1/projects/{pid}/sources/{src}/selection", {"tables": tables})
    result = post(f"/v1/projects/{pid}/extract", {})
    assert all(s.get("extracted") and not s.get("error") for s in result["sources"]), result["sources"]
    k = "\x1f".join
    patch(f"/v1/projects/{pid}/annotations", {"changes": {
        k(["hospital", "main", "patients"]): {"description": "One row per patient registered at the hospital.",
                                              "business_name": "Patient", "classification": "PII"},
        k(["hospital", "main", "patients", "uhid"]): {"description": "Unique hospital ID printed on the patient card.",
                                                      "classification": "PII"},
    }})
    return pid
