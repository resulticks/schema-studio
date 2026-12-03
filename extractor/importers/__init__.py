"""Schema files as sources: SQL DDL, JSON Schema / OpenAPI, schema JSON or YAML (Schema Extractor / DocGen output),
DBML, Markdown data dictionaries and column CSVs, read into the same DatabaseSchema a live database gives."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from ..models import (
    CheckConstraint, Column, DatabaseSchema, ForeignKey, Index, Namespace, Relationship, SourceType, Table,
    UniqueConstraint, View,
)

FILE_FORMATS = {
    "auto": "Detect from the file",
    "sql": "SQL DDL (CREATE TABLE ...)",
    "json_schema": "JSON Schema or OpenAPI",
    "schema_json": "Schema JSON / YAML (Schema Extractor or DocGen output)",
    "dbml": "DBML (dbdiagram.io)",
    "markdown": "Markdown data dictionary",
    "csv": "CSV, one row per column",
}
SHORT_LABELS = {"sql": "SQL DDL", "json_schema": "JSON Schema", "schema_json": "Schema JSON", "dbml": "DBML",
                "markdown": "Markdown", "csv": "CSV"}
EXTENSIONS = {".sql": "sql", ".ddl": "sql", ".dbml": "dbml", ".md": "markdown", ".markdown": "markdown",
              ".csv": "csv", ".tsv": "csv"}
ACCEPT = ".sql,.ddl,.json,.yaml,.yml,.dbml,.md,.markdown,.csv,.tsv"
MAX_FILE_BYTES = 20 * 1024 * 1024


def _load_structured(text: str, suffix: str):
    if suffix in (".yaml", ".yml"):
        return yaml.safe_load(text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def detect_format(text: str, filename: str = "") -> str:
    from .json_schema import looks_like_json_schema

    suffix = Path(filename).suffix.lower()
    if suffix in EXTENSIONS:
        return EXTENSIONS[suffix]
    doc = _load_structured(text, suffix)
    if doc is not None:
        return "json_schema" if looks_like_json_schema(doc) else "schema_json"
    head = text.lstrip()[:2000].upper()
    if "CREATE TABLE" in head or "CREATE VIEW" in head or "CREATE SCHEMA" in head:
        return "sql"
    if head.startswith(("TABLE ", "PROJECT ")) or "\nTABLE " in head:
        return "dbml"
    if head.startswith("#") or "\n|" in head:
        return "markdown"
    return "csv"


def parse_schema_file(text: str, filename: str = "", fmt: str = "auto", dialect: str | None = None) -> DatabaseSchema:
    """Read one schema file. Raises ValueError with a readable message when it can't be read."""
    fmt = (fmt or "auto").lower()
    if fmt not in FILE_FORMATS:
        raise ValueError(f"Unknown file format '{fmt}'. Use one of: {', '.join(FILE_FORMATS)}")
    if fmt == "auto":
        fmt = detect_format(text, filename)
    stem = Path(filename).stem or "schema"
    if fmt == "sql":
        from .sql_ddl import parse_ddl
        schema = parse_ddl(text, dialect)
    elif fmt == "json_schema":
        from .json_schema import parse_json_schema
        doc = _load_structured(text, Path(filename).suffix.lower())
        if not isinstance(doc, dict):
            raise ValueError("The file is not a JSON or YAML object")
        schema = parse_json_schema(doc, stem)
    elif fmt == "schema_json":
        schema = _native(text, Path(filename).suffix.lower(), filename)
    else:
        schema = _via_docgen(text, fmt, filename)
    schema.source_type = SourceType.FILE
    schema.database = schema.database or stem
    schema.server_version = SHORT_LABELS[fmt]
    return schema


def _native(text: str, suffix: str, filename: str) -> DatabaseSchema:
    doc = _load_structured(text, suffix)
    if not isinstance(doc, dict):
        raise ValueError("The file is not a JSON or YAML object")
    produced_by_docgen = "documentation" in doc or any(
        "is_view" in t or "description_source" in t for ns in doc.get("namespaces") or [] for t in ns.get("tables") or [])
    if "namespaces" in doc and not produced_by_docgen:
        try:
            schema = DatabaseSchema.model_validate({k: v for k, v in doc.items() if k not in ("sources", "source_type")})
            for ns in schema.namespaces:          # catalog output: keep "source.schema" names, drop the link
                ns.source = None
            return schema
        except ValueError:
            pass                                  # DocGen's enriched JSON and other shapes: let DocGen read it
    return _via_docgen(text, "json", filename)


def _via_docgen(text: str, fmt: str, filename: str) -> DatabaseSchema:
    try:
        from docgen.models import InputFormat
        from docgen.parsers import parse_schema
    except ImportError as exc:                    # the extractor used on its own, without DocGen
        raise ValueError(f"Reading {fmt} files needs the Schema DocGen package (part of Schema Studio)") from exc
    doc, _ = parse_schema(text, InputFormat(fmt if fmt != "schema_json" else "json"), filename)
    return from_docgen(doc)


def _col(c) -> Column:
    comment = c.comment or (c.description if c.description_source in (None, "curated", "source", "llm") else None)
    return Column(name=c.name, ordinal=c.ordinal, data_type=c.data_type, generic_type=c.generic_type,
                  nullable=c.nullable, default=c.default, autoincrement=c.autoincrement, comment=comment,
                  business_name=c.business_name, classification=c.classification, tags=list(c.tags),
                  extras=dict(c.extras))


def from_docgen(doc) -> DatabaseSchema:
    """DocGen's parsed model -> the extractor's model (views split out again, inferred keys dropped)."""
    namespaces = []
    for ns in doc.namespaces:
        out = Namespace(name=ns.name)
        for t in ns.tables:
            cols = [_col(c) for c in t.columns]
            comment = t.comment or t.description
            if t.is_view:
                out.views.append(View(name=t.name, comment=comment, columns=cols, business_name=t.business_name,
                                      classification=t.classification, tags=list(t.tags)))
                continue
            out.tables.append(Table(
                name=t.name, comment=comment, columns=cols,
                primary_key=[] if t.primary_key_inferred else list(t.primary_key), primary_key_name=t.primary_key_name,
                foreign_keys=[ForeignKey(name=f.name, columns=f.columns, referred_schema=f.referred_schema,
                                         referred_table=f.referred_table, referred_columns=f.referred_columns,
                                         on_delete=f.on_delete, on_update=f.on_update)
                              for f in t.foreign_keys if not f.inferred],
                indexes=[Index(name=i.name, columns=i.columns, unique=i.unique) for i in t.indexes],
                unique_constraints=[UniqueConstraint(name=u.name, columns=u.columns) for u in t.unique_constraints],
                check_constraints=[CheckConstraint(name=k.name, expression=k.expression) for k in t.check_constraints],
                relationships=[Relationship(name=r.name, target_schema=r.target_schema, target_table=r.target_table,
                                            cardinality=r.cardinality, labels=r.labels) for r in t.relationships],
                business_name=t.business_name, classification=t.classification, tags=list(t.tags)))
        namespaces.append(out)
    return DatabaseSchema(database=doc.database, namespaces=namespaces, warnings=list(doc.warnings))


__all__ = ["ACCEPT", "FILE_FORMATS", "MAX_FILE_BYTES", "detect_format", "parse_schema_file"]
