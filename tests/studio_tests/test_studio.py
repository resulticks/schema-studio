"""Schema Studio end to end: extractor project -> DocGen run -> ontology in OntoView, over the real HTTP service."""
import io
import json
import subprocess
import sys
import time
import zipfile

import httpx
import pytest
from studio_helpers import ROOT, build_project, free_port
from openpyxl import load_workbook
from rdflib import Graph


@pytest.fixture()
def studio(studio_env):
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "studio", "serve", "--port", str(port)], cwd=ROOT, env=studio_env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base, timeout=60) as c:
        for _ in range(150):
            try:
                if c.get("/studio/health").status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.1)
        yield c
    proc.terminate()
    proc.wait(timeout=10)


def _api(c):
    def call(method):
        def go(path, body=None):
            r = c.request(method, path, json=body)
            assert r.status_code < 300, (path, r.status_code, r.text)
            return r.json() if r.content else None
        return go
    return call("POST"), call("PUT"), call("PATCH")


def _wait(c, pid, rid, timeout=120):
    for _ in range(timeout * 4):
        run = c.get(f"/studio/v1/projects/{pid}/runs/{rid}").json()
        if run["status"] in ("completed", "failed"):
            return run
        time.sleep(0.25)
    raise AssertionError("run did not finish")


def test_one_service_serves_every_component(studio):
    assert studio.get("/health").json()["version"] == "1.4.0"              # extractor at /
    assert studio.get("/docgen/health").json()["version"] == "1.2.0"
    info = studio.get("/studio/v1/info").json()
    assert info["product"] == "RESUL - Schema Manager"
    assert set(info["components"]) == {"extractor", "docgen", "ontoview"}
    assert studio.get("/v1/meta").json()["extensions"] == {"studio": "/studio/v1/info"}
    page = studio.get("/ontoview/")
    assert page.status_code == 200 and "/ontoview/_dash-component-suites/" in page.text
    assert studio.get("/ontoview/_dash-layout").status_code == 200
    assert "Schema" in studio.get("/").text                                  # the editor UI
    # the standalone DocGen API still works under /docgen, with prefixed download links
    r = studio.post("/docgen/v1/jobs?wait=true", files={"file": ("h.dbml", b"Table t { id int [pk] }")})
    assert r.json()["status"] == "completed"
    assert r.json()["files"][0]["download_url"].startswith("/docgen/v1/jobs/")


def test_document_a_project_and_open_its_ontology(studio, dbs, crm):
    post, put, patch = _api(studio)
    pid = build_project(post, put, patch, dbs, crm)

    run = post(f"/studio/v1/projects/{pid}/document", {"domain_hint": "hospital, cards and CRM",
                                                        "author": "Mani Gopalaratnam"})
    assert run["status"] in ("queued", "running")
    run = _wait(studio, pid, run["run_id"])
    assert run["status"] == "completed", run["error"]
    assert run["summary"]["sources"] == 4 and run["summary"]["associations"] >= 1
    assert run["summary"]["foreign_keys_inferred"] == 0                    # nothing guessed across sources
    names = {f["filename"].rsplit(".", 1)[1] for f in run["files"]}
    assert names == {"json", "sql", "dbml", "xlsx", "pptx", "ttl", "owl"}
    assert run["viewer_url"] == f"/ontoview/?project={pid}&run={run['run_id']}"

    # curated text from the editor reaches the outputs untouched
    enriched = next(f for f in run["files"] if f["filename"].endswith(".json"))
    doc = studio.get(enriched["download_url"]).json()
    hospital = next(ns for ns in doc["namespaces"] if ns.get("source") == "hospital")
    patients = next(t for t in hospital["tables"] if t["name"] == "patients")
    assert patients["description"] == "One row per patient registered at the hospital."
    assert patients["description_source"] == "curated" and patients["classification"] == "PII"
    uhid = next(c for c in patients["columns"] if c["name"] == "uhid")
    assert uhid["description"] == "Unique hospital ID printed on the patient card."

    xlsx = next(f for f in run["files"] if f["filename"].endswith(".xlsx"))
    wb = load_workbook(io.BytesIO(studio.get(xlsx["download_url"]).content))
    assert {"Overview", "Tables", "Columns", "Relationships"} <= set(wb.sheetnames)
    ttl = next(f for f in run["files"] if f["filename"].endswith(".ttl"))
    assert len(Graph().parse(data=studio.get(ttl["download_url"]).text, format="turtle")) > 100

    z = zipfile.ZipFile(io.BytesIO(studio.get(f"/studio/v1/projects/{pid}/runs/{run['run_id']}/download").content))
    assert len(z.namelist()) == 7

    # runs are listed, survive as files, and go away with the project
    assert [r["run_id"] for r in studio.get(f"/studio/v1/projects/{pid}/runs").json()] == [run["run_id"]]
    assert studio.get(f"/studio/v1/projects/{pid}/runs/{run['run_id']}/files/run.json").status_code == 404
    assert studio.get(f"/studio/v1/projects/{pid}/runs/{run['run_id']}/files/..%2Frun.json").status_code == 404
    assert studio.delete(f"/v1/projects/{pid}").status_code == 204
    assert studio.get(f"/studio/v1/projects/{pid}/runs/{run['run_id']}").status_code == 404


def test_clear_errors(studio, dbs, crm):
    post, put, patch = _api(studio)
    pid = post("/v1/projects", {"name": "Empty"})["id"]
    r = studio.post(f"/studio/v1/projects/{pid}/document", json={})
    assert r.status_code == 409 and "Extract at least one source" in r.json()["detail"]
    r = studio.post(f"/studio/v1/projects/{pid}/document", json={"provider": "anthropic"})
    assert r.status_code in (409, 422)
    assert studio.post("/studio/v1/projects/nope0000000/document", json={}).status_code == 404

    pid = build_project(post, put, patch, dbs, crm, name="Keys")
    r = studio.post(f"/studio/v1/projects/{pid}/document", json={"provider": "anthropic"})
    assert r.status_code == 422 and "not configured" in r.json()["detail"]


def test_pipeline_cli(tmp_path, dbs, studio_env):
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, "-m", "studio", "pipeline", "--source", "sqlite", "--database",
                        str(dbs["hospital"]), "--domain", "hospital", "--out", str(out)],
                       cwd=ROOT, env=studio_env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    result = json.loads(r.stdout)
    assert any(f.endswith(".ttl") for f in result["files"]) and any(f.endswith(".md") for f in result["files"])
    assert result["summary"]["tables"] >= 5
    help_text = subprocess.run([sys.executable, "-m", "studio"], cwd=ROOT, capture_output=True, text=True).stdout
    for cmd in ("serve", "extract", "document", "view", "pipeline", "demo-crm"):
        assert cmd in help_text


def test_er_diagram_is_an_editable_powerpoint(studio, dbs, crm):
    from lxml import etree
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    post, put, patch = _api(studio)
    pid = build_project(post, put, patch, dbs, crm)
    r = studio.post(f"/studio/v1/projects/{pid}/er-diagram", json={"max_columns_per_box": 10})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.presentationml")
    assert 'filename="Demo_Group_landscape_ER_diagram.pptx"' in r.headers["content-disposition"]
    prs = Presentation(io.BytesIO(r.content))
    groups = connectors = glued = 0
    texts = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
                groups += 1
                texts += [c.text_frame.text for c in sh.shapes if c.has_text_frame]
            elif sh.shape_type == MSO_SHAPE_TYPE.LINE:
                connectors += 1
                xml = etree.tostring(sh._element).decode()
                glued += "stCxn" in xml and "endCxn" in xml
    assert groups >= 14 and connectors >= 10 and glued == connectors        # tables are shapes, lines glued to them
    assert any("Patient" in t for t in texts)                                 # curated business name used
    first = " ".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
    assert "Fully editable" in first
    assert studio.post("/studio/v1/projects/nope0000000/er-diagram", json={}).status_code == 404


def test_reset_sources_and_start_again(studio, dbs, crm):
    post, put, patch = _api(studio)
    pid = build_project(post, put, patch, dbs, crm)
    run = post(f"/studio/v1/projects/{pid}/document?wait=true", {"outputs": ["ttl"]})
    assert run["status"] == "completed"
    post(f"/v1/projects/{pid}/generate", {"formats": ["json"]})

    p = post(f"/v1/projects/{pid}/reset", {"keep_annotations": True})
    assert p["sources"] == [] and p["outputs"] == [] and len(p["annotations"]) == 2
    assert studio.get(f"/studio/v1/projects/{pid}/runs").json() == []             # runs go too
    assert studio.post(f"/studio/v1/projects/{pid}/er-diagram", json={}).status_code == 409

    # adding the same source back reattaches the kept descriptions
    put(f"/v1/projects/{pid}/sources/hospital", {"connection": {"source_type": "sqlite", "database": str(dbs["hospital"])}})
    post(f"/v1/projects/{pid}/extract", {})
    doc = studio.get(f"/v1/projects/{pid}/preview?format=json").json()
    patients = next(t for ns in doc["namespaces"] for t in ns["tables"] if t["name"] == "patients")
    assert patients["description"] == "One row per patient registered at the hospital."

    p = post(f"/v1/projects/{pid}/reset", {"keep_annotations": False})
    assert p["sources"] == [] and p["annotations"] == {}
    assert studio.post("/v1/projects/nope0000000/reset", json={}).status_code == 404


def test_drivers_command(studio_env):
    r = subprocess.run([sys.executable, "-m", "studio", "drivers"], cwd=ROOT, env=studio_env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0
    for name in ("postgresql", "snowflake", "sqlite", "hubspot"):
        assert name in r.stdout
    assert "requirements-drivers.txt" in r.stdout or "All drivers are installed." in r.stdout


def test_schema_files_alongside_databases(studio, dbs):
    from studio_helpers import EXAMPLES
    post, put, patch = _api(studio)
    pid = post("/v1/projects", {"name": "Mixed estate"})["id"]
    put(f"/v1/projects/{pid}/sources/hospital", {"connection": {"source_type": "sqlite", "database": str(dbs["hospital"])}})
    for name, f, dialect in (("loyalty", "loyalty_postgres.sql", "postgres"), ("orders_api", "orders_api.openapi.yaml", "")):
        r = studio.post(f"/v1/projects/{pid}/sources/{name}/file", data={"dialect": dialect},
                        files={"file": (f, (EXAMPLES / f).read_bytes())})
        assert r.status_code == 200, r.text
    p = post(f"/v1/projects/{pid}/extract", {})
    assert all(s["status"] == "extracted" for s in p["sources"])

    run = post(f"/studio/v1/projects/{pid}/document?wait=true", {"outputs": ["json", "ttl", "pptx", "xlsx"]})
    assert run["status"] == "completed", run["error"]
    assert run["summary"]["sources"] == 3
    doc = studio.get(next(f["download_url"] for f in run["files"] if f["filename"].endswith(".json"))).json()
    assert {s["name"]: s["source_type"] for s in doc["sources"]} == {"hospital": "sqlite", "loyalty": "file",
                                                                     "orders_api": "file"}
    tables = {(ns["source"], t["name"]) for ns in doc["namespaces"] for t in ns["tables"]}
    assert {("loyalty", "point_txns"), ("orders_api", "order_line"), ("hospital", "patients")} <= tables
    ttl = studio.get(next(f["download_url"] for f in run["files"] if f["filename"].endswith(".ttl"))).text
    assert "loyalty (Schema file)" in ttl
    r = studio.post(f"/studio/v1/projects/{pid}/er-diagram", json={})
    assert r.status_code == 200 and len(r.content) > 20_000
