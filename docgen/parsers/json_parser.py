"""JSON input: schema-extractor canonical JSON, or a simple {"tables": [...]} / [...] form."""
from __future__ import annotations

import json
from typing import Any

from ..models import DatabaseSchema, Table
from .common import add_fk, clean_ident, ensure_namespace, new_column, parse_reference, renumber, to_bool


def parse_json(text: str) -> DatabaseSchema:
    data = json.loads(text)
    if isinstance(data, dict) and "namespaces" in data:
        schema = DatabaseSchema.model_validate(data)
        for ns in schema.namespaces:          # fold views into tables so they're documented too
            for v in ns.views:
                ns.tables.append(Table(name=v.name, columns=v.columns, is_view=True, comment=v.comment,
                                       business_name=v.business_name, description=v.description,
                                       classification=v.classification, tags=v.tags,
                                       extras={**v.extras, "materialized": v.materialized, "definition": v.definition}))
            ns.views = []
        return schema
    tables = data.get("tables") if isinstance(data, dict) else data
    if not isinstance(tables, list):
        raise ValueError("JSON must be schema-extractor output, {\"tables\": [...]} or a list of tables")
    schema = DatabaseSchema(database=data.get("database") if isinstance(data, dict) else None,
                            source_type="json")
    for t in tables:
        _simple_table(schema, t)
    return schema


def _simple_table(schema: DatabaseSchema, t: dict[str, Any]) -> None:
    name = t.get("name") or t.get("table") or t.get("table_name")
    if not name:
        raise ValueError(f"Table entry without a name: {str(t)[:80]}")
    ns = ensure_namespace(schema, t.get("schema"))
    table = Table(name=clean_ident(name), comment=t.get("description") or t.get("comment"),
                  primary_key=list(t.get("primary_key") or []))
    for c in t.get("columns") or t.get("fields") or []:
        if isinstance(c, str):
            c = {"name": c}
        col = new_column(c.get("name") or c.get("column"), c.get("data_type") or c.get("type"),
                         to_bool(c.get("nullable"), True),
                         comment=c.get("description") or c.get("comment"),
                         default=None if c.get("default") is None else str(c.get("default")))
        table.columns.append(col)
        if to_bool(c.get("pk") or c.get("primary_key"), False) and col.name not in table.primary_key:
            table.primary_key.append(col.name)
        ref = c.get("references") or c.get("fk") or c.get("foreign_key")
        if ref and (parsed := parse_reference(str(ref))):
            if not parsed[2]:
                parsed = (parsed[0], parsed[1], [])
            add_fk(table, [col.name], parsed)
    for fk in t.get("foreign_keys") or []:
        add_fk(table, fk["columns"], (fk.get("referred_schema"), fk["referred_table"], fk.get("referred_columns", [])))
    renumber(table)
    ns.tables.append(table)
