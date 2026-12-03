from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from extractor.main import app
from extractor.models import ConnectionConfig, ExtractOptions, OutputFormat

client = TestClient(app)


def _body(db: Path, **extra):
    return {"connection": {"source_type": "sqlite", "database": str(db)}, **extra}


def test_health_and_sources():
    assert client.get("/health").json()["status"] == "ok"
    sources = {s["source_type"]: s for s in client.get("/v1/sources").json()}
    assert sources["sqlite"]["driver_installed"] is True
    assert "postgresql" in sources and "mongodb" in sources


def test_extract_sqlite_full(sqlite_db):
    r = client.post("/v1/extract?include_schema=true", json=_body(
        sqlite_db, formats=["json", "yaml", "sql", "markdown", "dbml"],
        options={"include_view_definitions": True}))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["summary"]["tables"] == 3
    assert data["summary"]["views"] == 1
    assert len(data["files"]) == 5

    tables = {t["name"]: t for t in data["schema_definition"]["namespaces"][0]["tables"]}
    orders = tables["orders"]
    assert orders["primary_key"] == ["id"]
    fk = orders["foreign_keys"][0]
    assert fk["referred_table"] == "customers" and fk["on_delete"] == "CASCADE"
    assert any(ix["name"] == "ix_orders_customer" for ix in orders["indexes"])
    assert tables["order_items"]["primary_key"] == ["order_id", "line_no"]
    assert tables["customers"]["check_constraints"]
    email = next(c for c in tables["customers"]["columns"] if c["name"] == "email")
    assert email["nullable"] is False

    for f in data["files"]:
        d = client.get(f["download_url"])
        assert d.status_code == 200 and len(d.content) == f["size_bytes"]


def test_download_endpoint_formats(sqlite_db):
    for fmt in OutputFormat:
        r = client.post(f"/v1/extract/download?format={fmt.value}", json=_body(sqlite_db))
        assert r.status_code == 200
        assert "attachment" in r.headers["content-disposition"]
    ddl = client.post("/v1/extract/download?format=sql", json=_body(sqlite_db)).text
    assert 'CREATE TABLE "orders"' in ddl and "ON DELETE CASCADE" in ddl


def test_generated_ddl_round_trips(sqlite_db, tmp_path):
    """The SQL output must recreate an equivalent database."""
    import sqlite3
    ddl = client.post("/v1/extract/download?format=sql", json=_body(sqlite_db)).text
    copy = tmp_path / "copy.db"
    con = sqlite3.connect(copy)
    con.executescript(ddl)
    con.close()
    a = client.post("/v1/extract?include_schema=true", json=_body(sqlite_db, options={"include_views": False})).json()
    b = client.post("/v1/extract?include_schema=true", json=_body(copy, options={"include_views": False})).json()
    def strip(d):
        return [(t["name"], [c["name"] for c in t["columns"]], t["primary_key"], len(t["foreign_keys"]))
                           for t in d["schema_definition"]["namespaces"][0]["tables"]]
    assert strip(a) == strip(b)


def test_table_filters(sqlite_db):
    r = client.post("/v1/extract?include_schema=true",
                    json=_body(sqlite_db, options={"include_tables": ["order*"], "include_views": False}))
    names = [t["name"] for t in r.json()["schema_definition"]["namespaces"][0]["tables"]]
    assert names == ["order_items", "orders"]


def test_missing_file_and_bad_request(tmp_path):
    r = client.post("/v1/extract", json=_body(tmp_path / "nope.db"))
    assert r.status_code == 403
    r = client.post("/v1/extract", json={"connection": {"source_type": "postgresql"}})
    assert r.status_code == 422  # host required


def test_missing_driver_is_reported():
    r = client.post("/v1/extract", json={"connection": {
        "source_type": "oracle", "host": "db", "username": "u", "password": "s3cret!"}})
    assert r.status_code in (422, 502)
    assert "s3cret!" not in r.text


def test_path_traversal_blocked():
    assert client.get("/v1/schemas/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_duckdb(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "wh.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA sales")
    con.execute("CREATE TABLE sales.region (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL)")
    con.execute("CREATE TABLE sales.fact (id BIGINT PRIMARY KEY, region_id INTEGER REFERENCES sales.region(id), amt DECIMAL(10,2) CHECK (amt >= 0))")
    con.execute("CREATE INDEX ix_fact_region ON sales.fact(region_id)")
    con.execute("CREATE VIEW sales.v_amt AS SELECT region_id, SUM(amt) AS amt FROM sales.fact GROUP BY 1")
    con.close()
    r = client.post("/v1/extract?include_schema=true", json={
        "connection": {"source_type": "duckdb", "database": str(path)},
        "options": {"include_schemas": ["sales"]}, "formats": ["json", "dbml"]})
    assert r.status_code == 200, r.text
    ns = r.json()["schema_definition"]["namespaces"]
    assert [n["name"] for n in ns] == ["sales"]
    fact = next(t for t in ns[0]["tables"] if t["name"] == "fact")
    assert fact["foreign_keys"][0]["referred_table"] == "region"
    assert fact["foreign_keys"][0]["referred_schema"] == "sales"
    assert fact["primary_key"] == ["id"]
    assert [c["name"] for c in fact["columns"]] == ["id", "region_id", "amt"]
    assert fact["indexes"][0]["columns"] == ["region_id"]
    assert fact["check_constraints"]
    assert ns[0]["views"][0]["name"] == "v_amt" and len(ns[0]["views"][0]["columns"]) == 2
    assert r.json()["warnings"] == []


def test_mongo_inference_with_fake_collection():
    from datetime import datetime
    from bson import ObjectId
    from extractor.extractors.mongo_extractor import MongoExtractor

    docs = [
        {"_id": ObjectId(), "name": "a", "age": 30, "tags": ["x"], "address": {"city": "SG"}},
        {"_id": ObjectId(), "name": "b", "age": "unknown", "joined": datetime(2024, 1, 1),
         "orders": [{"sku": "A1", "qty": 2}]},
    ]

    class FakeColl:
        full_name = "db.users"
        def aggregate(self, *a, **k): return iter(docs)

    ext = MongoExtractor(ConnectionConfig(source_type="mongodb", host="x"), ExtractOptions())
    cols = {c.name: c for c in ext._infer(FakeColl())}
    assert cols["age"].data_type == "int|string" and cols["age"].generic_type == "MIXED"
    assert cols["address.city"].nullable is True
    assert cols["orders[].sku"].data_type == "string"
    assert cols["_id"].nullable is False and cols["_id"].data_type == "objectId"
    assert cols["joined"].extras["presence_ratio"] == 0.5


def test_markdown_tables_are_fixed_width(sqlite_db):
    from extractor.writers import display_width
    md = client.post("/v1/extract/download?format=markdown", json=_body(sqlite_db)).text
    block: list[str] = []
    for line in md.splitlines() + [""]:
        if line.startswith("|"):
            block.append(line)
        elif block:
            assert len({display_width(b) for b in block}) == 1, block
            block = []


def test_display_width_handles_wide_and_combining_chars():
    from extractor.writers import display_width, md_table
    assert display_width("abc") == 3
    assert display_width("日本") == 4          # full-width
    assert display_width("e\u0301") == 1      # e + combining acute
    rows = md_table(["Name", "City"], [["தமிழ்", "Chennai"], ["日本", "Tokyo"], ["Bob", "SG"]])
    assert len({display_width(r) for r in rows}) == 1
