"""Multi-source extraction, exact selection, discovery, annotations and dialect-specific descriptions."""
import duckdb
import pytest

from extractor.catalog import apply_annotations, merge
from extractor.descriptions import export_csv, import_csv
from extractor.models import (
    Annotation, CatalogRequest, Column, ConnectionConfig, DatabaseSchema, ExtractOptions, Namespace, OutputFormat,
    SourceSpec, SourceType, Table, annotation_key,
)
from extractor.service import discover, extract_catalog, extract_source
from extractor.writers import render


@pytest.fixture()
def duck_db(tmp_path):
    path = tmp_path / "wh.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA sales")
    con.execute("CREATE TABLE sales.region (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL)")
    con.execute("CREATE TABLE sales.patients (id INTEGER PRIMARY KEY, region_id INTEGER REFERENCES sales.region(id))")
    con.execute("CREATE TABLE main.patients (pid INTEGER PRIMARY KEY)")
    con.execute("COMMENT ON TABLE sales.region IS 'Sales regions'")
    con.close()
    return path


def _src(name, kind, path, **opts):
    return SourceSpec(name=name, connection=ConnectionConfig(source_type=kind, database=str(path)),
                      options=ExtractOptions(**opts))


def test_exact_selection(sqlite_db, duck_db):
    schema, err = extract_source(_src("h", "sqlite", sqlite_db, tables=["orders", "main.customers"]))
    assert err is None
    assert sorted(t.name for ns in schema.namespaces for t in ns.tables) == ["customers", "orders"]
    assert not any(ns.views for ns in schema.namespaces)
    # qualified names pick one schema even when the table name exists in two
    schema, _ = extract_source(_src("w", "duckdb", duck_db, tables=["sales.patients"]))
    assert [(ns.name, [t.name for t in ns.tables]) for ns in schema.namespaces] == [("sales", ["patients"])]
    # a bare name matches in every schema
    schema, _ = extract_source(_src("w", "duckdb", duck_db, tables=["PATIENTS"]))
    assert sorted(ns.name for ns in schema.namespaces) == ["main", "sales"]


def test_discover(sqlite_db, duck_db):
    d = discover(ConnectionConfig(source_type="sqlite", database=str(sqlite_db)))
    objs = {o.name: o.kind for ns in d.namespaces for o in ns.objects}
    assert objs == {"customers": "table", "orders": "table", "order_items": "table", "v_customer_totals": "view"}
    d = discover(ConnectionConfig(source_type="duckdb", database=str(duck_db)))
    assert {ns.name for ns in d.namespaces} == {"main", "sales"}


def test_multi_source_merge_and_failure(sqlite_db, duck_db, tmp_path):
    req = CatalogRequest(name="combo", sources=[
        _src("hospital", "sqlite", sqlite_db), _src("wh", "duckdb", duck_db),
        _src("missing", "sqlite", tmp_path / "nope.db")])
    schema, status = extract_catalog(req)
    assert status["missing"]["ok"] is False and "not found" in status["missing"]["error"]
    names = {ns.name for ns in schema.namespaces}
    assert names == {"hospital.main", "wh.main", "wh.sales"}
    assert {s.name for s in schema.sources} == {"hospital", "wh"}
    assert schema.source_type is None and schema.database == "combo"
    # FKs are re-pointed at the prefixed namespace so the same table name in two sources can't collide
    pat = next(t for ns in schema.namespaces if ns.name == "wh.sales" for t in ns.tables if t.name == "patients")
    assert pat.foreign_keys[0].referred_schema == "wh.sales"
    assert any("missing" in w for w in schema.warnings)
    with pytest.raises(Exception):
        extract_catalog(req.model_copy(update={"continue_on_error": False}))


def test_duplicate_source_names_rejected(sqlite_db):
    with pytest.raises(ValueError):
        CatalogRequest(sources=[_src("a", "sqlite", sqlite_db), _src("a", "sqlite", sqlite_db)])


def test_databases_shorthand_expands():
    spec = SourceSpec(name="erp", connection=ConnectionConfig(source_type="mysql", host="h"),
                      databases=["finance", "stock-2024"])
    assert [(s.name, s.connection.database) for s in spec.expand()] == [
        ("erp_finance", "finance"), ("erp_stock-2024", "stock-2024")]


def _schema():
    t = Table(name="person", primary_key=["id"], columns=[
        Column(name="id", ordinal=1, data_type="INT", nullable=False),
        Column(name="code", ordinal=2, data_type="VARCHAR(10)"),
        Column(name="secret", ordinal=3, data_type="TEXT", comment="from the DBA")])
    other = Table(name="tmp", columns=[Column(name="x", ordinal=1, data_type="INT")])
    return DatabaseSchema(source_type=SourceType.POSTGRESQL, database="db",
                          namespaces=[Namespace(name="public", tables=[t, other])])


def test_apply_annotations():
    k = lambda *a: annotation_key("src", "public", *a)  # noqa: E731
    out = apply_annotations(_schema(), "src", {
        k("person"): Annotation(description="A person", business_name="Person", tags=["core"]),
        k("person", "code"): Annotation(primary_key=True, data_type="CHAR(10)", description="Short code"),
        k("person", "secret"): Annotation(include=False),
        k("tmp"): Annotation(include=False)})
    tables = out.namespaces[0].tables
    assert [t.name for t in tables] == ["person"]
    p = tables[0]
    assert (p.description, p.business_name, p.tags) == ("A person", "Person", ["core"])
    assert [c.name for c in p.columns] == ["id", "code"]
    assert p.primary_key == ["id", "code"]
    code = p.columns[1]
    assert code.data_type == "CHAR(10)" and code.extras["extracted_data_type"] == "VARCHAR(10)"
    assert code.nullable is False                 # PK columns become NOT NULL


def _described(dialect):
    s = _schema()
    s.source_type = dialect
    t = s.namespaces[0].tables[0]
    t.description = "People's register"
    t.columns[1].description = "Short code"
    return s


def test_sql_descriptions_per_dialect():
    pg = render(_described(SourceType.POSTGRESQL), OutputFormat.SQL)
    assert """COMMENT ON TABLE "public"."person" IS 'People''s register';""" in pg
    assert """COMMENT ON COLUMN "public"."person"."secret" IS 'from the DBA';""" in pg   # source comment kept
    my = render(_described(SourceType.MYSQL), OutputFormat.SQL)
    assert """"code" VARCHAR(10) COMMENT 'Short code'""" in my and ") COMMENT='People''s register';" in my
    ms = render(_described(SourceType.MSSQL), OutputFormat.SQL)
    assert "sp_addextendedproperty N'MS_Description', N'Short code'" in ms and "N'COLUMN', N'code'" in ms
    lite = render(_described(SourceType.SQLITE), OutputFormat.SQL)
    assert "-- People's register" in lite and "/* Short code */" in lite


def test_markdown_and_dbml_show_descriptions():
    s = _described(SourceType.POSTGRESQL)
    s.namespaces[0].tables[0].business_name = "Person"
    md = render(s, OutputFormat.MARKDOWN)
    assert "**Business name:** Person" in md and "People's register" in md and "Short code" in md
    assert "Described:** 1 of 2 tables/views, 2 of 4 columns" in md
    dbml = render(s, OutputFormat.DBML)
    assert "note: 'Person — People\\'s register'" in dbml


def test_descriptions_csv_round_trip_and_ambiguity():
    a, b = _schema(), _schema()
    raw = [("one", a), ("two", b)]
    anns = {}
    text = export_csv(raw, anns)
    assert text.startswith("﻿") and text.count("\r\n") == 1 + 2 * (2 + 4)
    csv_in = ("source,schema,table,column,description,include,tags\n"
              "one,public,person,code,Short code,,a; b\n"
              ",,person,secret,Ambiguous,,\n"            # exists in both sources
              "two,,person,,Person table,,\n"             # schema omitted but source narrows it
              "one,public,tmp,,,N,\n"
              "one,public,nope,,x,,\n")
    result = import_csv(csv_in, raw, anns)
    assert result["updated"] == 3 and len(result["ambiguous"]) == 1 and len(result["unmatched"]) == 1
    assert anns[annotation_key("one", "public", "person", "code")].tags == ["a", "b"]
    assert anns[annotation_key("two", "public", "person")].description == "Person table"
    assert anns[annotation_key("one", "public", "tmp")].include is False


def test_merge_single_source_keeps_names():
    s = merge("x", [("only", _schema(), None)])
    assert [ns.name for ns in s.namespaces] == ["public"] and s.namespaces[0].source == "only"
    assert s.database == "db" and s.source_type == SourceType.POSTGRESQL
