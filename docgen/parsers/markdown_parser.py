"""Markdown input: Schema Extractor data dictionaries (single or multi-source), or any document with a heading
per table followed by a pipe table of its columns.

Understood from Schema Extractor 1.2+: "# Source `x`" sections and the "## Sources" table, business name /
classification / tags lines, table description paragraphs, Business Name, Keys, Description and
Classification columns, foreign keys to "source.schema.table(col)", picklist values ("values: a, b") and
"**Associations:**" lines.
"""
from __future__ import annotations

import re

from ..models import DatabaseSchema, Relationship, SourceInfo, Table
from .common import (
    add_fk, clean_ident, ensure_namespace, new_column, normalize_header, parse_reference, renumber, split_classification,
    to_bool,
)

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
KIND = re.compile(r"^(table|view|materialized view|collection|entity)\s*[:\-]?\s*", re.I)
FK_NOTE = re.compile(r"FK\s*(?:->|→|=>|references?)\s*([^;|]+)", re.I)
VALUES = re.compile(r"values:\s*(.+?)(?:\s*\(\+(\d+) more\))?\s*(?:;|$)", re.I)
META = re.compile(r"\*\*(Business name|Classification|Tags):\*\*\s*(.+?)(?=\s*·\s*\*\*|$)", re.I)
ASSOC = re.compile(r"^\*\*Associations:\*\*\s*(.+)$", re.I)
ASSOC_ITEM = re.compile(r"^\s*([^()]+?)\s*(?:\((.*)\))?\s*$")

NAME_COLS = {"column", "field", "name", "column_name", "field_name", "attribute", "columns"}
TYPE_COLS = {"type", "types", "data_type", "datatype", "column_type"}
NULL_COLS = {"nullable", "null", "is_nullable", "allow_null", "required"}
DEFAULT_COLS = {"default", "default_value"}
NOTE_COLS = {"notes", "note", "description", "comment", "comments", "remarks", "definition"}
KEY_COLS = {"key", "pk", "keys", "constraint", "constraints"}
BN_COLS = {"business_name", "label", "display_name", "business_term"}
CLASS_COLS = {"classification", "sensitivity", "data_classification"}
TAG_COLS = {"tags", "tag"}
SKIP_HEADINGS = ("extraction warnings", "indexes", "relationships")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def _strip_md(text: str) -> str:
    """Remove inline code ticks and bold/italic markers, but keep underscores inside identifiers."""
    text = text.replace("`", "")
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), text)
    return text.strip()


def _is_rule(line: str) -> bool:
    return bool(re.match(r"^\s*\|?[\s:|-]+\|?\s*$", line))


class _Pending:
    """Table heading seen; collecting its meta lines and description until the column table arrives."""

    def __init__(self, name: str, is_view: bool):
        self.name, self.is_view = name, is_view
        self.meta: dict[str, str] = {}
        self.text: list[str] = []
        self.table: Table | None = None      # set once the column table is parsed


def parse_markdown(text: str) -> DatabaseSchema:
    schema = DatabaseSchema(source_type="markdown")
    lines = text.splitlines()
    source: str | None = None
    ns_name: str | None = None
    pending: _Pending | None = None
    sources_table = False
    in_code = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            i += 1
            continue
        h = HEADING.match(line)
        if h:
            level, title = len(h.group(1)), _strip_md(h.group(2))
            low = title.lower()
            sources_table = False
            if level == 1 and low.startswith("schema:"):
                schema.database = title.split(":", 1)[1].strip() or None
                pending = None
            elif level == 1 and low.startswith("source "):
                source = clean_ident(title[7:].strip()) or None
                ns_name, pending = None, None
            elif level <= 2 and low == "sources":
                sources_table, pending = True, None
            elif low.startswith("schema ") and level <= 2:
                own = clean_ident(title[7:].strip()) or None
                ns_name = f"{source}.{own}" if source and own else (source or own)
                ns = ensure_namespace(schema, ns_name)
                ns.source, ns.schema_name = source, own
                pending = None
            elif low.startswith(SKIP_HEADINGS):
                pending = None
            else:
                kind = KIND.match(title)
                is_view = bool(kind and "view" in kind.group(1).lower())
                pending = _Pending(clean_ident(title[kind.end():] if kind else title), is_view)
            i += 1
            continue

        is_table = line.lstrip().startswith("|") and i + 1 < len(lines) and _is_rule(lines[i + 1])
        if is_table:
            header = [normalize_header(c) for c in _cells(line)]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append(_cells(lines[j]))
                j += 1
            if sources_table and "source" in header:
                _sources(schema, header, rows)
            elif pending and pending.table is None and any(x in NAME_COLS for x in header):
                pending.table = _table_from_rows(schema, ns_name, source, pending, header, rows)
            i = j
            continue

        stripped = line.strip()
        if pending is not None and stripped:
            if pending.table is None:
                metas = META.findall(stripped)
                if metas:
                    pending.meta.update({k.lower(): v.strip() for k, v in metas})
                elif not stripped.startswith(("**", "Estimated documents", "-", ">")):
                    pending.text.append(stripped)
            elif m := ASSOC.match(stripped):
                _associations(pending.table, m.group(1), ns_name)
        i += 1
    if not schema.all_tables():
        raise ValueError("No tables found: expected headings followed by a pipe table with a column/field column")
    return schema


def _sources(schema: DatabaseSchema, header: list[str], rows: list[list[str]]) -> None:
    idx = {h: n for n, h in enumerate(header)}
    for r in rows:
        get = lambda k: r[idx[k]].strip() if k in idx and idx[k] < len(r) else ""  # noqa: E731
        if get("source"):
            schema.sources.append(SourceInfo(name=_strip_md(get("source")), source_type=get("type") or None,
                                             database=get("database") or None, server_version=get("version") or None))


def _associations(table: Table, text: str, ns_name: str | None) -> None:
    for item in text.split(";"):
        m = ASSOC_ITEM.match(_strip_md(item))
        if not m or not m.group(1):
            continue
        labels = [x.strip() for x in (m.group(2) or "").split(",") if x.strip()]
        table.relationships.append(Relationship(target_schema=ns_name, target_table=clean_ident(m.group(1)),
                                                labels=labels or ["Unlabelled"]))


def _pick(header: list[str], names: set[str]) -> int | None:
    return next((i for i, h in enumerate(header) if h in names), None)


def _table_from_rows(schema, ns_name, source, pending: _Pending, header, rows) -> Table:
    ns = ensure_namespace(schema, ns_name)
    if source and not ns.source:
        ns.source = source
    table = Table(name=pending.name, is_view=pending.is_view)
    if pending.text:
        table.comment = " ".join(pending.text)
    if bn := pending.meta.get("business name"):
        table.business_name = bn
    if cls := pending.meta.get("classification"):
        table.classification = cls
    if tags := pending.meta.get("tags"):
        table.tags = [t.strip() for t in tags.split(",") if t.strip()]

    ic, it, inl = _pick(header, NAME_COLS), _pick(header, TYPE_COLS), _pick(header, NULL_COLS)
    idf, inote, ikey = _pick(header, DEFAULT_COLS), _pick(header, NOTE_COLS), _pick(header, KEY_COLS)
    ibn, icls, itag = _pick(header, BN_COLS), _pick(header, CLASS_COLS), _pick(header, TAG_COLS)
    get = lambda r, k: r[k] if k is not None and k < len(r) else ""  # noqa: E731
    for r in rows:
        cname = _strip_md(get(r, ic))
        if not cname:
            continue
        nullable = to_bool(get(r, inl), True)
        if inl is not None and header[inl] == "required":
            nullable = not to_bool(get(r, inl), False)
        notes = get(r, inote)
        keys = get(r, ikey) if ikey is not None else notes     # a Keys column is authoritative; else read notes
        comment_parts = [p.strip() for p in notes.split(";")
                         if p.strip() and not re.match(r"^(PK|FK\b|auto-increment|values:)", p.strip(), re.I)]
        if ikey is not None:                 # a dedicated keys column: the description is the whole cell
            comment_parts = [notes.strip()] if notes.strip() else []
        col = new_column(cname, _strip_md(get(r, it)), nullable,
                         default=get(r, idf) or None, comment="; ".join(comment_parts) or None)
        if bn := _strip_md(get(r, ibn)):
            col.business_name = bn
        if icls is not None and (cell := get(r, icls).strip()):
            col.classification, tags = split_classification(cell) if itag is None else (cell, [])
            col.tags = tags
        if itag is not None and (cell := get(r, itag).strip()):
            col.tags = [t.strip() for t in re.split(r"[,;]", cell) if t.strip()]
        if re.search(r"auto-increment", keys, re.I):
            col.autoincrement = True
        if m := VALUES.search(get(r, ikey) or ""):
            col.extras["allowed_values"] = [v.strip() for v in m.group(1).split(",") if v.strip()]
            if m.group(2):
                col.extras["allowed_values_more"] = int(m.group(2))
        table.columns.append(col)
        pk_pattern = r"\bPK\b|\bprimary key\b" if ikey is None else r"\bPK\b|^\s*primary"
        if re.search(pk_pattern, keys, re.I) and col.name not in table.primary_key:
            table.primary_key.append(col.name)
        fk = FK_NOTE.search(keys)
        if fk and (ref := parse_reference(fk.group(1))):
            add_fk(table, [col.name], ref)
    renumber(table)
    ns.tables.append(table)
    return table
