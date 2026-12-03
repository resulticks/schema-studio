"""Helpers shared by the parsers."""
from __future__ import annotations

import re

from ..models import Column, DatabaseSchema, ForeignKey, Namespace, Table

TRUE_WORDS = {"y", "yes", "true", "t", "1", "x", "pk", "pri", "primary", "✓", "✔"}
FALSE_WORDS = {"n", "no", "false", "f", "0", ""}


def to_bool(value, default: bool | None = None) -> bool | None:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in TRUE_WORDS:
        return True
    if s in FALSE_WORDS:
        return False
    return default


def clean_ident(name: str) -> str:
    """Strip quoting/backticks/brackets around an identifier."""
    name = name.strip()
    if len(name) >= 2 and name[0] == name[-1] and name[0] in "\"`'":
        name = name[1:-1]
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    return name.replace('\\"', '"').strip()


def split_qualified(name: str) -> list[str]:
    """Split schema.table respecting quotes: '"my schema"."t"' -> ['my schema', 't']."""
    parts, buf, quote = [], "", None
    for ch in name.strip():
        if quote:
            if ch == quote:
                quote = None
            else:
                buf += ch
        elif ch in "\"`":
            quote = ch
        elif ch == ".":
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    return [p.strip() for p in parts if p.strip() != ""]


_REF_RE = re.compile(r"^\s*(?P<target>[^()]+?)\s*(?:\((?P<cols>[^)]*)\))?\s*$")


def parse_reference(text: str) -> tuple[str | None, str, list[str]] | None:
    """Parse 'schema.table.col', 'table.col', 'table(col)', 'schema.table(col1, col2)'."""
    text = text.strip().strip("`")
    if not text:
        return None
    m = _REF_RE.match(text)
    if not m:
        return None
    target, cols = m.group("target"), m.group("cols")
    parts = split_qualified(target)
    if cols is not None:
        col_list = [clean_ident(c) for c in cols.split(",") if c.strip()]
        # keep every qualifier: "source.schema.table(col)" from multi-source catalogs -> schema "source.schema"
        schema, table = (".".join(parts[:-1]), parts[-1]) if len(parts) >= 2 else (None, parts[-1])
        return schema, table, col_list
    if len(parts) >= 3:
        return parts[-3], parts[-2], [parts[-1]]
    if len(parts) == 2:
        return None, parts[0], [parts[1]]
    return None, parts[0], []


def ensure_namespace(schema: DatabaseSchema, name: str | None) -> Namespace:
    for ns in schema.namespaces:
        if ns.name == name:
            return ns
    ns = Namespace(name=name)
    schema.namespaces.append(ns)
    return ns


def add_fk(table: Table, columns: list[str], ref: tuple[str | None, str, list[str]], **kw) -> None:
    schema, ref_table, ref_cols = ref
    if any(fk.columns == columns and fk.referred_table == ref_table for fk in table.foreign_keys):
        return
    table.foreign_keys.append(ForeignKey(columns=columns, referred_schema=schema,
                                         referred_table=ref_table, referred_columns=ref_cols, **kw))


def renumber(table: Table) -> None:
    for i, c in enumerate(table.columns, 1):
        if not c.ordinal:
            c.ordinal = i


def normalize_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def new_column(name: str, data_type: str | None, nullable: bool | None = True, **kw) -> Column:
    return Column(name=clean_ident(name), data_type=(data_type or "UNKNOWN").strip() or "UNKNOWN",
                  nullable=True if nullable is None else nullable, **kw)


KNOWN_CLASSIFICATIONS = {"public", "internal", "confidential", "restricted", "pii", "sensitive pii", "financial",
                         "health", "secret", "phi", "pci"}


def split_classification(text: str) -> tuple[str | None, list[str]]:
    """'PII, core, golden-record' -> ('PII', ['core', 'golden-record']); 'match-key' -> (None, ['match-key']).

    Schema Extractor writes classification and tags in one cell, classification first."""
    items = [x.strip() for x in re.split(r"[,;]", text or "") if x.strip()]
    if items and items[0].lower() in KNOWN_CLASSIFICATIONS:
        return items[0], items[1:]
    return None, items
