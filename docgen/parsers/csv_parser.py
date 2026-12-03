"""CSV input: one row per column (information_schema exports, data dictionaries, hand-made sheets), and the
Schema Extractor descriptions sheet (source, schema, table, column, object_type, data_type, source_comment,
business_name, description, classification, tags, include) - read as a schema or applied on top of one."""
from __future__ import annotations

import csv
import io

from ..models import DatabaseSchema, SourceInfo, Table
from .common import add_fk, ensure_namespace, new_column, normalize_header, parse_reference, renumber, to_bool

DESCRIPTION_SHEET = {"object_type", "source_comment", "business_name", "include"}

ALIASES = {
    "schema": ["table_schema", "schema", "schema_name", "owner", "namespace", "database"],
    "table": ["table_name", "table", "entity", "entity_name", "collection", "object_name", "tablename"],
    "column": ["column_name", "column", "field", "field_name", "attribute", "columnname"],
    "type": ["data_type", "type", "datatype", "column_type", "data_type_name"],
    "nullable": ["is_nullable", "nullable", "null", "allow_null", "allows_null"],
    "required": ["required", "mandatory", "not_null"],
    "pk": ["is_pk", "pk", "primary_key", "is_primary_key", "is_primary", "column_key", "key"],
    "references": ["references", "fk", "foreign_key", "ref", "fk_reference", "references_to"],
    "fk_table": ["fk_table", "referenced_table", "ref_table", "referenced_table_name", "parent_table"],
    "fk_column": ["fk_column", "referenced_column", "ref_column", "referenced_column_name", "parent_column"],
    "default": ["column_default", "default", "default_value"],
    "description": ["description", "comment", "column_comment", "remarks", "definition", "column_description"],
    "table_description": ["table_description", "table_comment", "table_remarks"],
    "ordinal": ["ordinal_position", "ordinal", "position", "seq", "column_id"],
}


def _map_headers(fieldnames: list[str]) -> dict[str, str]:
    norm = {normalize_header(f): f for f in fieldnames}
    out = {}
    for key, names in ALIASES.items():
        for n in names:
            if n in norm:
                out[key] = norm[n]
                break
    return out


def _reader(text: str) -> csv.DictReader:
    text = text.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return csv.DictReader(io.StringIO(text), dialect=dialect)


def _rows(reader: csv.DictReader) -> list[dict[str, str]]:
    names = {f: normalize_header(f) for f in reader.fieldnames or []}
    return [{names[k]: (v or "").strip() for k, v in r.items() if k in names} for r in reader]


def _excluded(row: dict) -> bool:
    return row.get("include", "").upper() in ("N", "NO", "FALSE", "0")


def _tags(text: str) -> list[str]:
    return [t.strip() for t in text.replace(",", ";").split(";") if t.strip()]


def _annotate(obj, row: dict, source_comment: bool = True) -> None:
    if source_comment and row.get("source_comment"):
        obj.comment = row["source_comment"]
    if row.get("description"):
        obj.description, obj.description_source = row["description"], "curated"
    if row.get("business_name"):
        obj.business_name, obj.name_source = row["business_name"], "curated"
    if row.get("classification"):
        obj.classification = row["classification"]
    if row.get("tags"):
        obj.tags = _tags(row["tags"])


def is_description_sheet(text: str) -> bool:
    fields = {normalize_header(f) for f in (_reader(text).fieldnames or [])}
    return "table" in fields and len(fields & DESCRIPTION_SHEET) >= 3


def parse_description_sheet(text: str) -> DatabaseSchema:
    """The extractor's descriptions CSV as a schema of its own (names, types and documentation; no keys)."""
    rows = [r for r in _rows(_reader(text)) if r.get("table")]
    sources = list(dict.fromkeys(r.get("source", "") for r in rows if r.get("source")))
    multi = len(sources) > 1
    schema = DatabaseSchema(source_type="csv", sources=[SourceInfo(name=x) for x in sources])
    tables: dict[tuple, Table] = {}
    skipped: set[tuple] = set()
    for r in rows:
        src, sch = r.get("source") or None, r.get("schema") or None
        ns_name = f"{src}.{sch}" if multi and src and sch else (src if multi else sch)
        key = (ns_name, r["table"])
        if key in skipped:
            continue
        if key not in tables:
            ns = ensure_namespace(schema, ns_name)
            ns.source, ns.schema_name = src, sch
            tables[key] = Table(name=r["table"], is_view="view" in r.get("object_type", "").lower())
            ns.tables.append(tables[key])
        table = tables[key]
        if not r.get("column"):
            if _excluded(r):
                skipped.add(key)
                next(n for n in schema.namespaces if n.name == ns_name).tables.remove(table)
                continue
            _annotate(table, r)
            continue
        if _excluded(r):
            continue
        col = new_column(r["column"], r.get("data_type", ""), True)
        _annotate(col, r)
        table.columns.append(col)
    for t in tables.values():
        renumber(t)
    schema.namespaces = [n for n in schema.namespaces if n.tables]
    if not schema.all_tables():
        raise ValueError("Descriptions CSV contained no table rows")
    schema.warnings.append("Descriptions CSV has no keys or nullability; feed the catalog JSON as the input and "
                           "this sheet as --descriptions to keep them")
    return schema


def apply_descriptions(schema: DatabaseSchema, text: str) -> dict:
    """Overlay a descriptions CSV on a parsed schema. Filled cells win; blank cells leave values alone;
    include = N drops the table or column. Rows match on source, schema, table, column (source/schema optional)."""
    rows = _rows(_reader(text))
    if not rows or "table" not in rows[0]:
        raise ValueError("Descriptions CSV needs at least 'table' and 'description' columns")
    index: dict[tuple, list] = {}
    for ns, t in schema.all_tables():
        src, own = (ns.source or "").lower(), (ns.schema_name or ns.name or "").lower()
        full = (ns.name or "").lower()
        targets = [(None, t)] + [(c, t) for c in t.columns]
        for c, tbl in targets:
            cn = (c.name.lower() if c else "")
            for k in ((src, own, t.name.lower(), cn), (src, full, t.name.lower(), cn), ("", full, t.name.lower(), cn),
                      ("", own, t.name.lower(), cn), (src, "", t.name.lower(), cn), ("", "", t.name.lower(), cn)):
                index.setdefault(k, []).append((ns, tbl, c))
    updated, unmatched, ambiguous, dropped = 0, [], [], 0
    for line, r in enumerate(rows, start=2):
        if not r.get("table"):
            continue
        k = (r.get("source", "").lower(), r.get("schema", "").lower(), r["table"].lower(), r.get("column", "").lower())
        hits = index.get(k) or index.get((k[0], "", k[2], k[3])) or index.get(("", "", k[2], k[3])) or []
        hits = list({(id(t), id(c)): (ns, t, c) for ns, t, c in hits}.values())
        if not hits:
            unmatched.append({"line": line, "table": r["table"], "column": r.get("column", "")})
            continue
        if len(hits) > 1:
            ambiguous.append({"line": line, "table": r["table"], "column": r.get("column", ""), "matches": len(hits)})
            continue
        ns, t, c = hits[0]
        if _excluded(r):
            if c is None:
                ns.tables = [x for x in ns.tables if x is not t]
            else:
                t.columns = [x for x in t.columns if x is not c]
                renumber(t)
            dropped += 1
            continue
        before = (c or t).model_dump()
        _annotate(c or t, r, source_comment=False)
        updated += (c or t).model_dump() != before
    if dropped:               # keys and associations must not point at excluded tables or columns
        live = {(ns.name, t.name): {c.name for c in t.columns} for ns, t in schema.all_tables()}
        for ns, t in schema.all_tables():
            t.foreign_keys = [fk for fk in t.foreign_keys
                              if set(fk.columns) <= live[(ns.name, t.name)]
                              and set(fk.referred_columns) <= live.get((fk.referred_schema or ns.name, fk.referred_table), set())]
            t.relationships = [r for r in t.relationships if (r.target_schema or ns.name, r.target_table) in live]
            t.primary_key = [c for c in t.primary_key if c in live[(ns.name, t.name)]]
    if unmatched:
        schema.warnings.append(f"Descriptions CSV: {len(unmatched)} row(s) matched no table or column")
    if ambiguous:
        schema.warnings.append(f"Descriptions CSV: {len(ambiguous)} row(s) matched several objects; add source/schema")
    return {"rows": len(rows), "updated": updated, "dropped": dropped, "unmatched": unmatched, "ambiguous": ambiguous}


def parse_csv(text: str) -> DatabaseSchema:
    if is_description_sheet(text):
        return parse_description_sheet(text)
    reader = _reader(text)
    cols = _map_headers(reader.fieldnames or [])
    if "table" not in cols or "column" not in cols:
        raise ValueError(f"CSV needs table and column headers; found {reader.fieldnames}")
    get = lambda row, k: (row.get(cols[k]) or "").strip() if k in cols else ""  # noqa: E731

    schema = DatabaseSchema(source_type="csv")
    tables: dict[tuple[str | None, str], Table] = {}
    for row in reader:
        tname, cname = get(row, "table"), get(row, "column")
        if not tname or not cname:
            continue
        sname = get(row, "schema") or None
        key = (sname, tname)
        if key not in tables:
            tables[key] = Table(name=tname, comment=get(row, "table_description") or None)
            ensure_namespace(schema, sname).tables.append(tables[key])
        table = tables[key]
        nullable = to_bool(get(row, "nullable"), True)
        if "required" in cols and "nullable" not in cols:
            nullable = not to_bool(get(row, "required"), False)
        ordinal = get(row, "ordinal")
        col = new_column(cname, get(row, "type"), nullable, default=get(row, "default") or None,
                         comment=get(row, "description") or None,
                         ordinal=int(ordinal) if ordinal.isdigit() else 0)
        table.columns.append(col)
        if to_bool(get(row, "pk"), False):
            table.primary_key.append(col.name)
        ref = get(row, "references")
        if not ref and get(row, "fk_table"):
            ref = f"{get(row, 'fk_table')}({get(row, 'fk_column')})" if get(row, "fk_column") else get(row, "fk_table")
        if ref and (parsed := parse_reference(ref)):
            add_fk(table, [col.name], parsed)
    for t in tables.values():
        t.columns.sort(key=lambda c: c.ordinal or 10**6)
        renumber(t)
    if not tables:
        raise ValueError("CSV contained no table/column rows")
    return schema
