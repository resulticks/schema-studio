"""Schema files as sources: SQL DDL in several dialects, JSON Schema, OpenAPI, schema JSON, DBML, Markdown, CSV."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from extractor.importers import detect_format, parse_schema_file
from extractor.importers.sql_ddl import parse_ddl

ROOT = Path(__file__).resolve().parents[2]
STUDIO = ROOT / "examples" / "studio"
DOCGEN = ROOT / "examples" / "docgen"


def _tables(schema):
    return {t.name: t for ns in schema.namespaces for t in ns.tables}


def test_postgres_ddl():
    s = parse_schema_file((STUDIO / "loyalty_postgres.sql").read_text(), "loyalty_postgres.sql", dialect="postgres")
    t = _tables(s)
    assert set(t) == {"members", "stores", "point_txns"}
    assert s.namespaces[0].name == "loyalty" and [v.name for v in s.namespaces[0].views] == ["v_member_balance"]
    assert [c.name for c in s.namespaces[0].views[0].columns] == ["member_id", "card_no", "points_balance"]
    m = t["members"]
    assert m.comment == "One row per enrolled loyalty member" and m.primary_key == ["member_id"]
    assert m.columns[0].autoincrement and not m.columns[0].nullable
    card = next(c for c in m.columns if c.name == "card_no")
    assert card.data_type == "VARCHAR(19)" and not card.nullable and card.comment.startswith("Printed card")
    tier = next(c for c in m.columns if c.name == "tier_cd")
    assert tier.default == "'BLUE'" and tier.extras["allowed_values"] == ["BLUE", "SILVER", "GOLD", "PLATINUM"]
    p = t["point_txns"]
    assert p.primary_key == ["txn_id"] and p.primary_key_name == "pk_point_txns"
    fks = {(tuple(f.columns), f.referred_table, f.on_delete) for f in p.foreign_keys}
    assert fks == {(("member_id",), "members", "CASCADE"), (("store_id",), "stores", None)}   # inline + ALTER
    assert [(i.name, i.columns) for i in p.indexes] == [("ix_point_txns_member", ["member_id", "txn_ts"])]
    assert s.warnings == ["Skipped statements: GRANT ×1"]


@pytest.mark.parametrize("dialect,ddl,expect", [
    ("mysql", """CREATE TABLE `products` (`id` int unsigned NOT NULL AUTO_INCREMENT COMMENT 'Surrogate key',
       `sku` varchar(40) NOT NULL, `category_id` int DEFAULT NULL, PRIMARY KEY (`id`), UNIQUE KEY `uq_sku` (`sku`),
       KEY `ix_cat` (`category_id`), CONSTRAINT `fk_cat` FOREIGN KEY (`category_id`) REFERENCES `categories` (`id`)
       ) ENGINE=InnoDB COMMENT='Product master';
       CREATE TABLE `categories` (`id` int NOT NULL PRIMARY KEY, `name` varchar(80));""",
     {"products": (["id"], 1, "Product master"), "categories": (["id"], 0, None)}),
    ("tsql", """CREATE TABLE [dbo].[Customer] ([CustomerID] INT IDENTITY(1,1) NOT NULL, [Name] NVARCHAR(100) NOT NULL,
       CONSTRAINT [PK_Customer] PRIMARY KEY CLUSTERED ([CustomerID] ASC));
       GO
       CREATE TABLE [dbo].[Invoice] ([InvoiceID] INT NOT NULL PRIMARY KEY, [CustomerID] INT NOT NULL
       FOREIGN KEY REFERENCES [dbo].[Customer]([CustomerID]), [Amount] MONEY);""",
     {"Customer": (["CustomerID"], 0, None), "Invoice": (["InvoiceID"], 1, None)}),
    ("oracle", """CREATE TABLE hr.departments (department_id NUMBER(4) CONSTRAINT dept_pk PRIMARY KEY,
       department_name VARCHAR2(30) NOT NULL);
       CREATE TABLE hr.employees (employee_id NUMBER(6) PRIMARY KEY, department_id NUMBER(4)
       CONSTRAINT emp_dept_fk REFERENCES hr.departments (department_id), salary NUMBER(8,2));
       COMMENT ON TABLE hr.employees IS 'Staff';""",
     {"departments": (["department_id"], 0, None), "employees": (["employee_id"], 1, "Staff")}),
    ("snowflake", """create or replace table analytics.public.events (event_id varchar(36) not null primary key,
       user_id number(38,0), payload variant, created_at timestamp_ntz) comment = 'Raw events';""",
     {"events": (["event_id"], 0, "Raw events")}),
    (None, """CREATE TABLE a (id INTEGER PRIMARY KEY, b_id INTEGER REFERENCES b(id));
       CREATE TABLE b (id INTEGER PRIMARY KEY);""", {"a": (["id"], 1, None), "b": (["id"], 0, None)}),
])
def test_dialects(dialect, ddl, expect):
    t = _tables(parse_ddl(ddl.replace("\n       GO\n", "\n"), dialect))
    for name, (pk, n_fk, comment) in expect.items():
        assert t[name].primary_key == pk, name
        assert len(t[name].foreign_keys) == n_fk, name
        assert t[name].comment == comment, name


def test_bad_statements_are_reported_not_fatal():
    s = parse_ddl("CREATE TABLE ok (id INT PRIMARY KEY);\nCREATE PROCEDURE p AS BEGIN SELECT 1; END;\n"
                  "INSERT INTO ok VALUES (1);", "postgres")
    assert list(_tables(s)) == ["ok"] and s.warnings
    with pytest.raises(ValueError, match="No CREATE TABLE"):
        parse_ddl("SELECT 1;", None)
    with pytest.raises(ValueError, match="Unknown SQL dialect"):
        parse_ddl("CREATE TABLE x (id int);", "nosuchdb")


def test_openapi_and_json_schema():
    s = parse_schema_file((STUDIO / "orders_api.openapi.yaml").read_text(), "orders_api.openapi.yaml")
    t = _tables(s)
    assert s.database == "Orders API" and set(t) == {"customer", "order", "order_line"}     # Address is flattened
    c = t["customer"]
    assert c.primary_key == ["customerId"] and c.comment == "A customer who can place orders"
    assert {"address.city", "address.postcode"} <= {x.name for x in c.columns}
    assert next(x for x in c.columns if x.name == "segment").extras["allowed_values"] == ["retail", "business", "vip"]
    assert next(x for x in c.columns if x.name == "customerId").data_type == "UUID"
    o = t["order"]
    assert [(f.columns, f.referred_table) for f in o.foreign_keys] == [(["customerId"], "customer")]  # from the array
    assert next(x for x in o.columns if x.name == "placedAt").data_type == "TIMESTAMP"
    assert [(f.columns, f.referred_table) for f in t["order_line"].foreign_keys] == [(["orderId"], "order")]

    doc = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "Person", "type": "object",
           "required": ["id"], "properties": {"id": {"type": "integer"}, "name": {"type": "string", "title": "Full name"},
                                               "employer": {"$ref": "#/$defs/Company"}},
           "$defs": {"Company": {"type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"}}}}}
    assert detect_format(json.dumps(doc), "person.json") == "json_schema"
    t = _tables(parse_schema_file(json.dumps(doc), "person.json"))
    assert set(t) == {"person", "company"}
    assert [(f.columns, f.referred_table) for f in t["person"].foreign_keys] == [(["employer_id"], "company")]
    assert next(x for x in t["person"].columns if x.name == "name").business_name == "Full name"


@pytest.mark.parametrize("name,tables,fks", [
    ("hospital.json", 14, 7), ("hospital.dbml", 14, 7), ("hospital.md", 14, 7), ("hospital.csv", 14, 7),
    ("landscape_v132.json", 17, 13),
])
def test_schema_files_from_other_tools(name, tables, fks):
    s = parse_schema_file((DOCGEN / name).read_text(), name)
    assert sum(len(ns.tables) for ns in s.namespaces) == tables
    assert sum(len(t.foreign_keys) for ns in s.namespaces for t in ns.tables) == fks


def test_upload_api_and_extraction(tmp_path, monkeypatch):
    import importlib

    import extractor.main
    importlib.reload(extractor.main)
    c = TestClient(extractor.main.app)
    meta = c.get("/v1/meta").json()
    assert "postgres" in meta["schema_files"]["sql_dialects"] and ".sql" in meta["schema_files"]["accept"]
    pid = c.post("/v1/projects", json={"name": "Files"}).json()["id"]
    r = c.post(f"/v1/projects/{pid}/sources/loyalty/file", data={"dialect": "postgres"},
               files={"file": ("loyalty_postgres.sql", (STUDIO / "loyalty_postgres.sql").read_bytes())})
    assert r.status_code == 200, r.text
    assert r.json()["file"]["tables"] == 4 and r.json()["file"]["format"] == "SQL DDL"
    r = c.post(f"/v1/projects/{pid}/sources/api/file",
               files={"file": ("orders_api.openapi.yaml", (STUDIO / "orders_api.openapi.yaml").read_bytes())})
    assert r.status_code == 200 and r.json()["file"]["tables"] == 3
    r = c.post(f"/v1/projects/{pid}/sources/bad/file", files={"file": ("x.sql", b"select 1;")})
    assert r.status_code == 422 and "No CREATE TABLE" in r.json()["detail"]
    assert c.post(f"/v1/projects/{pid}/sources/bad name/file", files={"file": ("x.sql", b"")}).status_code == 422

    disc = c.post(f"/v1/projects/{pid}/sources/loyalty/discover", json={}).json()
    assert {o["name"] for o in disc["namespaces"][0]["objects"]} == {"members", "stores", "point_txns", "v_member_balance"}
    c.put(f"/v1/projects/{pid}/sources/loyalty/selection", json={"tables": ["loyalty.members", "loyalty.stores"]})
    p = c.post(f"/v1/projects/{pid}/extract", json={}).json()
    assert [s["status"] for s in p["sources"]] == ["extracted", "extracted"]
    doc = c.get(f"/v1/projects/{pid}/preview?format=json").json()
    assert {(x["name"], x["source_type"]) for x in doc["sources"]} == {("loyalty", "file"), ("api", "file")}
    names = {t["name"] for ns in doc["namespaces"] for t in ns["tables"]}
    assert names == {"members", "stores", "customer", "order", "order_line"}
    assert "CREATE TABLE" in c.get(f"/v1/projects/{pid}/preview?format=sql").text

    stored = Path(p["sources"][0]["spec"]["connection"]["database"])
    assert stored.is_file()
    c.delete(f"/v1/projects/{pid}/sources/loyalty")
    assert not stored.exists()                                       # the stored copy goes with the source


def test_file_source_on_the_command_line(tmp_path):
    from extractor.cli import main
    out = tmp_path / "out"
    assert main(["--source", "file", "--database", str(STUDIO / "loyalty_postgres.sql"), "--dialect", "postgres",
                 "--format", "json", "--out", str(out), "--name", "loyalty"]) == 0
    doc = json.loads(next(out.glob("loyalty*.json")).read_text())
    assert {t["name"] for ns in doc["namespaces"] for t in ns["tables"]} == {"members", "stores", "point_txns"}
