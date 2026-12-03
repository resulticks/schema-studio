"""The editor's REST API: projects, sources, discovery, selection, extraction, annotations, generation."""
import io
import json
import zipfile

import duckdb
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMA_EXTRACTOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SCHEMA_EXTRACTOR_OUTPUT_DIR", str(tmp_path / "out"))
    import importlib

    import extractor.config
    import extractor.main
    extractor.config.get_settings.cache_clear()
    importlib.reload(extractor.main)
    return TestClient(extractor.main.app)


@pytest.fixture()
def duck(tmp_path):
    path = tmp_path / "wh.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA sales")
    con.execute("CREATE TABLE sales.region (id INTEGER PRIMARY KEY, name VARCHAR)")
    con.close()
    return path


def test_full_editor_flow(client, sqlite_db, duck, tmp_path):
    meta = client.get("/v1/meta").json()
    assert "PII" in meta["classifications"] and "markdown" in meta["formats"]

    pid = client.post("/v1/projects", json={"name": "Demo Group", "description": "demo"}).json()["id"]
    r = client.put(f"/v1/projects/{pid}/sources/hospital",
                   json={"connection": {"source_type": "sqlite", "database": str(sqlite_db)}})
    assert r.status_code == 200, r.text
    client.put(f"/v1/projects/{pid}/sources/wh", json={"connection": {"source_type": "duckdb", "database": str(duck)}})

    disc = client.post(f"/v1/projects/{pid}/sources/hospital/discover").json()
    assert {o["name"] for ns in disc["namespaces"] for o in ns["objects"]} >= {"orders", "customers"}
    r = client.put(f"/v1/projects/{pid}/sources/hospital/selection", json={"tables": ["main.orders", "main.customers"]})
    assert r.json()["sources"][0]["spec"]["options"]["tables"] == ["main.customers", "main.orders"]

    p = client.post(f"/v1/projects/{pid}/extract", json={}).json()
    assert [s["status"] for s in p["sources"]] == ["extracted", "extracted"]
    hosp = p["sources"][0]["extracted"]
    assert sorted(t["name"] for ns in hosp["namespaces"] for t in ns["tables"]) == ["customers", "orders"]
    assert p["summary"]["objects"] == 3

    sep = "\x1f"
    changes = {
        f"hospital{sep}main{sep}orders": {"description": "Customer orders", "business_name": "Order"},
        f"hospital{sep}main{sep}orders{sep}total": {"description": "Order total incl. tax", "classification": "Financial"},
        f"hospital{sep}main{sep}orders{sep}created_at": {"include": False},
        f"wh{sep}sales{sep}region": {"description": "Sales regions"},
    }
    r = client.patch(f"/v1/projects/{pid}/annotations", json={"changes": changes})
    assert r.status_code == 200 and r.json()["annotations"] == 4
    assert client.patch(f"/v1/projects/{pid}/annotations", json={"changes": {"bad-key": {}}}).status_code == 422
    # clearing: null and empty annotations both remove the entry
    client.patch(f"/v1/projects/{pid}/annotations", json={"changes": {f"wh{sep}sales{sep}region": None}})

    md = client.get(f"/v1/projects/{pid}/preview?format=markdown").text
    assert "Customer orders" in md and "Order total incl. tax" in md and "created_at" not in md
    assert "**Business name:** Order" in md and "# Source `wh`" in md and "Sales regions" not in md

    csv_text = client.get(f"/v1/projects/{pid}/descriptions.csv").text
    assert csv_text.startswith("﻿source,schema,table") and "Customer orders" in csv_text
    upload = "source,schema,table,column,description\nwh,sales,region,name,Region display name\n"
    res = client.post(f"/v1/projects/{pid}/descriptions",
                      files={"file": ("d.csv", upload.encode("utf-8"), "text/csv")}).json()
    assert res["updated"] == 1 and res["unmatched"] == []

    gen = client.post(f"/v1/projects/{pid}/generate", json={"formats": ["json", "markdown", "sql", "dbml"]}).json()
    assert len(gen["files"]) == 4 and gen["coverage"]["columns_described"] >= 2
    for f in gen["files"]:
        assert client.get(f["download_url"]).status_code == 200
    z = zipfile.ZipFile(io.BytesIO(client.get(gen["download_all"]).content))
    assert len(z.namelist()) == 4
    merged = json.loads(next(z.read(n) for n in z.namelist() if n.endswith(".json")))
    assert {ns["name"] for ns in merged["namespaces"]} == {"hospital.main", "wh.sales"}

    # re-extracting keeps annotations
    p = client.post(f"/v1/projects/{pid}/extract", json={"sources": ["hospital"]}).json()
    assert len(p["annotations"]) == 4 and p["orphan_annotations"] == []

    assert any(x["id"] == pid for x in client.get("/v1/projects").json())
    assert client.delete(f"/v1/projects/{pid}/sources/wh?drop_annotations=true").json()["annotations"].keys() \
        .__len__() == 3
    assert client.delete(f"/v1/projects/{pid}").status_code == 204
    assert client.get(f"/v1/projects/{pid}").status_code == 404


def test_passwords_never_written_to_disk(client, tmp_path):
    pid = client.post("/v1/projects", json={"name": "secrets"}).json()["id"]
    body = {"connection": {"source_type": "postgresql", "host": "127.0.0.1", "port": 1, "database": "x",
                           "username": "u", "password": "hunter2-secret"}}
    p = client.put(f"/v1/projects/{pid}/sources/pg", json=body).json()
    assert p["sources"][0]["secret_required"] and p["sources"][0]["credentials_in_memory"]
    body2 = {"connection": {"source_type": "postgresql", "url": "postgresql+psycopg://u:url-secret@127.0.0.1:1/x"}}
    client.put(f"/v1/projects/{pid}/sources/pg2", json=body2)
    on_disk = (tmp_path / "data" / "projects" / pid / "project.json").read_text()
    assert "hunter2-secret" not in on_disk and "url-secret" not in on_disk and "u:***@127.0.0.1" in on_disk
    shown = client.get(f"/v1/projects/{pid}").text
    assert "hunter2-secret" not in shown and "url-secret" not in shown

    # after a restart (vault empty) extraction asks for credentials instead of failing obscurely
    import extractor.main
    extractor.main.store.vault.drop(pid)
    p = client.post(f"/v1/projects/{pid}/extract", json={"sources": ["pg"]}).json()
    src = p["sources"][0]
    assert src["needs_credentials"] and "Credentials required" in src["error"]
    assert client.post(f"/v1/projects/{pid}/sources/pg/discover").status_code == 401
    # supplying it again runs the extraction (the connection itself fails here; the error must not leak it)
    p = client.post(f"/v1/projects/{pid}/extract",
                    json={"sources": ["pg"], "credentials": {"pg": {"password": "hunter2-secret"}}}).json()
    assert not p["sources"][0]["needs_credentials"] and "hunter2-secret" not in json.dumps(p)


def test_stateless_catalog_and_discover(client, sqlite_db, duck):
    r = client.post("/v1/discover", json={"connection": {"source_type": "duckdb", "database": str(duck)}})
    assert r.status_code == 200 and r.json()["namespaces"][0]["name"] == "sales"
    assert client.post("/v1/discover", json={"connection": {"source_type": "sqlite",
                                                             "database": "/nope.db"}}).status_code == 403
    body = {"name": "both", "formats": ["markdown", "json"], "sources": [
        {"name": "h", "connection": {"source_type": "sqlite", "database": str(sqlite_db)},
         "options": {"tables": ["orders"]}},
        {"name": "w", "connection": {"source_type": "duckdb", "database": str(duck)}}],
        "annotations": {"h\x1fmain\x1forders": {"description": "Orders table"}}}
    r = client.post("/v1/catalog/extract?include_schema=true", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["summary"]["tables"] == 2 and out["sources"]["h"]["ok"]
    assert "Orders table" in client.get(out["files"][0]["download_url"]).text


def test_ui_served_or_redirect(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (200, 307)
