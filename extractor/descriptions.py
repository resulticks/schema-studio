"""Descriptions spreadsheet: export a CSV of every table, view and column, edit it (e.g. in Excel), import it back.

Columns: source, schema, table, column, object_type, data_type, source_comment, business_name, description,
classification, tags, include. Blank cells on import leave existing values alone; `include` = N excludes.
Written as UTF-8 with a BOM so Excel shows Tamil, Thai, Chinese etc. correctly.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from .catalog import iter_objects
from .models import Annotation, DatabaseSchema, annotation_key

HEADERS = ["source", "schema", "table", "column", "object_type", "data_type", "source_comment",
           "business_name", "description", "classification", "tags", "include"]
EDITABLE = {"business_name", "description", "classification", "tags", "include"}


def export_csv(schemas: list[tuple[str, DatabaseSchema]], annotations: dict[str, Annotation]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(HEADERS)
    for source, schema in schemas:
        for ref in iter_objects(schema, source):
            ann = annotations.get(ref.key) or Annotation()
            obj = ref.obj
            data_type = getattr(obj, "data_type", "") if ref.kind == "column" else ""
            w.writerow([source, ref.namespace or "", ref.table, ref.column or "", ref.kind,
                        ann.data_type or data_type, getattr(obj, "comment", None) or "",
                        ann.business_name or "", ann.description or "", ann.classification or "",
                        "; ".join(ann.tags), "Y" if ann.include else "N"])
    return "﻿" + buf.getvalue()


def _norm(s: str) -> str:
    return s.strip().lower().replace(" ", "_")


def import_csv(text: str, schemas: list[tuple[str, DatabaseSchema]],
               annotations: dict[str, Annotation]) -> dict:
    """Merge a descriptions CSV into annotations (in place). Returns counts and unmatched rows."""
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    fields = {_norm(f): f for f in (reader.fieldnames or [])}
    if "table" not in fields:
        raise ValueError(f"Descriptions file needs at least 'table' and 'description' columns; found {reader.fieldnames}")
    get = lambda row, k: (row.get(fields[k]) or "").strip() if k in fields else ""  # noqa: E731

    # index known objects case-insensitively; a row may omit source/schema when unambiguous
    known: dict[tuple, list[str]] = {}
    for source, schema in schemas:
        for ref in iter_objects(schema, source):
            for key in ((source.lower(), (ref.namespace or "").lower(), ref.table.lower(), (ref.column or "").lower()),
                        ("", "", ref.table.lower(), (ref.column or "").lower()),
                        (source.lower(), "", ref.table.lower(), (ref.column or "").lower())):
                known.setdefault(key, []).append(ref.key)

    updated, unmatched, ambiguous, rows = 0, [], [], 0
    now = datetime.now(timezone.utc)
    for line_no, row in enumerate(reader, start=2):
        table = get(row, "table")
        if not table:
            continue
        rows += 1
        lookup = (get(row, "source").lower(), get(row, "schema").lower(), table.lower(), get(row, "column").lower())
        keys = known.get(lookup) or known.get((lookup[0], "", lookup[2], lookup[3])) \
            or known.get(("", "", lookup[2], lookup[3]))
        if not keys:
            unmatched.append({"line": line_no, "table": table, "column": get(row, "column")})
            continue
        keys = list(dict.fromkeys(keys))
        if len(keys) > 1:
            ambiguous.append({"line": line_no, "table": table, "column": get(row, "column"),
                              "matches": len(keys)})
            continue
        key = keys[0]
        ann = annotations.get(key, Annotation()).model_copy(deep=True)
        changed = False
        for field in ("business_name", "description", "classification"):
            if (val := get(row, field)) and val != getattr(ann, field):
                setattr(ann, field, val)
                changed = True
        if tags := get(row, "tags"):
            new = [t.strip() for t in tags.replace(",", ";").split(";") if t.strip()]
            if new != ann.tags:
                ann.tags, changed = new, True
        inc = get(row, "include").upper()
        if inc in ("N", "NO", "FALSE", "0") and ann.include:
            ann.include, changed = False, True
        elif inc in ("Y", "YES", "TRUE", "1") and not ann.include:
            ann.include, changed = True, True
        if changed:
            ann.updated_at = now
            annotations[key] = ann
            updated += 1
    return {"rows": rows, "updated": updated, "unmatched": unmatched, "ambiguous": ambiguous}


__all__ = ["HEADERS", "annotation_key", "export_csv", "import_csv"]
