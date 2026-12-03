"""Render the canonical DatabaseSchema (single source or merged catalog) into schema files.

Descriptions come from the editor or a descriptions file (`description`) and fall back to the comment
read from the database (`comment`). Business names, classifications and tags are rendered where the
format has a place for them.
"""
from __future__ import annotations

import unicodedata

import yaml

from .models import SAAS_SOURCES, DatabaseSchema, Namespace, OutputFormat, SourceType, Table, View

# dialects with COMMENT ON TABLE/COLUMN
COMMENT_ON_DIALECTS = {SourceType.POSTGRESQL, SourceType.ORACLE, SourceType.SNOWFLAKE, SourceType.DUCKDB}
INLINE_COMMENT_DIALECTS = {SourceType.MYSQL, SourceType.MARIADB}       # COLUMN ... COMMENT '...'
EXTENDED_PROPERTY_DIALECTS = {SourceType.MSSQL}                         # sp_addextendedproperty


def render(schema: DatabaseSchema, fmt: OutputFormat) -> str:
    return _RENDERERS[fmt](schema)


def desc(obj) -> str | None:
    """Edited description, else the database comment."""
    text = getattr(obj, "description", None) or getattr(obj, "comment", None)
    return text.strip() if text else None


def _source_type(schema: DatabaseSchema, ns: Namespace) -> SourceType | None:
    if ns.source:
        for s in schema.sources:
            if s.name == ns.source:
                return s.source_type
    return schema.source_type


def _groups(schema: DatabaseSchema) -> list[tuple[str | None, list[Namespace]]]:
    """Namespaces grouped by source, in source order (one group with key None for single-source schemas)."""
    if not schema.sources or len(schema.sources) == 1 and not any(ns.source for ns in schema.namespaces):
        return [(None, schema.namespaces)]
    order = [s.name for s in schema.sources]
    groups: dict[str | None, list[Namespace]] = {}
    for ns in schema.namespaces:
        groups.setdefault(ns.source, []).append(ns)
    return sorted(groups.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order))


# --------------------------------------------------------------------------- json / yaml

def to_json(schema: DatabaseSchema) -> str:
    return schema.model_dump_json(indent=2)


def to_yaml(schema: DatabaseSchema) -> str:
    return yaml.safe_dump(schema.model_dump(mode="json"), sort_keys=False, allow_unicode=True, width=120)


# --------------------------------------------------------------------------- SQL DDL

def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _qn(ns: str | None, name: str) -> str:
    return f"{_q(ns)}.{_q(name)}" if ns else _q(name)


def _s(value: str) -> str:
    return "'" + value.replace("'", "''").replace("\n", " ") + "'"


def _ns(value: str) -> str:
    return "N" + _s(value)


def _doc_line(obj) -> str | None:
    bits = []
    if getattr(obj, "business_name", None):
        bits.append(f"Business name: {obj.business_name}")
    if getattr(obj, "classification", None):
        bits.append(f"Classification: {obj.classification}")
    if getattr(obj, "tags", None):
        bits.append(f"Tags: {', '.join(obj.tags)}")
    return " | ".join(bits) or None


def _values_text(c, limit: int = 6) -> str | None:
    vals = c.extras.get("allowed_values") if c.extras else None
    if not vals:
        return None
    shown = ", ".join(str(v) for v in vals[:limit])
    return f"values: {shown}" + (f" (+{len(vals) - limit} more)" if len(vals) > limit else "")


def _rel_text(t) -> str | None:
    rels = getattr(t, "relationships", None)
    if not rels:
        return None
    return "; ".join(f"{r.target_table}" + (f" ({', '.join(r.labels)})" if r.labels and r.labels != ["Unlabelled"] else "")
                     for r in rels)


def _sql_comment_lines(text: str | None) -> list[str]:
    return [f"-- {line}" for line in (text or "").splitlines() if line.strip()]


def _table_ddl(schema_name: str | None, t: Table, dialect: SourceType | None, qualify_refs: bool) -> list[str]:
    inline = dialect in INLINE_COMMENT_DIALECTS
    plain = dialect not in COMMENT_ON_DIALECTS | INLINE_COMMENT_DIALECTS | EXTENDED_PROPERTY_DIALECTS
    saas = dialect in SAAS_SOURCES
    out: list[str] = []
    if line := _doc_line(t):
        out.append(f"-- {line}")
    if plain and desc(t):
        out += _sql_comment_lines(desc(t))
    if rel := _rel_text(t):
        out.append(f"-- Associated with: {rel}")
    body = []
    for c in t.columns:
        data_type = c.extras.get("sql_type", c.data_type) if saas and c.extras else c.data_type
        line = f"    {_q(c.name)} {data_type}"
        if not c.nullable:
            line += " NOT NULL"
        if c.default is not None:
            line += f" DEFAULT {c.default}"
        if inline and desc(c):
            line += f" COMMENT {_s(desc(c))}"
        note = desc(c)
        if saas and data_type != c.data_type:
            note = f"{c.data_type}{': ' + note if note else ''}"
        if plain and note:
            line += f"  /* {note.replace('*/', '* /')} */"
        body.append(line)
    if t.primary_key:
        prefix = f"CONSTRAINT {_q(t.primary_key_name)} " if t.primary_key_name else ""
        body.append(f"    {prefix}PRIMARY KEY ({', '.join(map(_q, t.primary_key))})")
    for u in t.unique_constraints:
        prefix = f"CONSTRAINT {_q(u.name)} " if u.name else ""
        body.append(f"    {prefix}UNIQUE ({', '.join(map(_q, u.columns))})")
    for ck in t.check_constraints:
        prefix = f"CONSTRAINT {_q(ck.name)} " if ck.name else ""
        body.append(f"    {prefix}CHECK ({ck.expression})")
    for fk in t.foreign_keys:
        prefix = f"CONSTRAINT {_q(fk.name)} " if fk.name else ""
        ref_schema = (fk.referred_schema or schema_name) if qualify_refs else None
        if ref_schema and "." in ref_schema and schema_name and "." not in schema_name:
            ref_schema = ref_schema.split(".", 1)[1]           # merged catalogs prefix the source
        line = (f"    {prefix}FOREIGN KEY ({', '.join(map(_q, fk.columns))}) "
                f"REFERENCES {_qn(ref_schema, fk.referred_table)} ({', '.join(map(_q, fk.referred_columns))})")
        if fk.on_delete:
            line += f" ON DELETE {fk.on_delete}"
        if fk.on_update:
            line += f" ON UPDATE {fk.on_update}"
        body.append(line)
    tail = f" COMMENT={_s(desc(t))}" if inline and desc(t) else ""
    out += [f"CREATE TABLE {_qn(schema_name, t.name)} (", ",\n".join(body), f"){tail};"]

    constraint_names = {u.name for u in t.unique_constraints if u.name}
    for ix in t.indexes:
        if not ix.name or ix.name in constraint_names or ix.extras.get("duplicates_constraint"):
            continue
        unique = "UNIQUE " if ix.unique else ""
        cols = ", ".join(c if "(" in c or " " in c else _q(c) for c in ix.columns)
        out.append(f"CREATE {unique}INDEX {_q(ix.name)} ON {_qn(schema_name, t.name)} ({cols});")
    out += _object_comments(schema_name, t, dialect, "TABLE")
    return out


def _object_comments(schema_name: str | None, obj: Table | View, dialect: SourceType | None, kind: str) -> list[str]:
    out = []
    if dialect in COMMENT_ON_DIALECTS:
        on = "TABLE" if dialect == SourceType.ORACLE or kind == "TABLE" else (
            "MATERIALIZED VIEW" if getattr(obj, "materialized", False) else "VIEW")
        if desc(obj):
            out.append(f"COMMENT ON {on} {_qn(schema_name, obj.name)} IS {_s(desc(obj))};")
        for c in obj.columns:
            if desc(c):
                out.append(f"COMMENT ON COLUMN {_qn(schema_name, obj.name)}.{_q(c.name)} IS {_s(desc(c))};")
    elif dialect in EXTENDED_PROPERTY_DIALECTS:
        sch = schema_name or "dbo"
        level1 = "VIEW" if kind == "VIEW" else "TABLE"
        if desc(obj):
            out.append(f"EXEC sp_addextendedproperty N'MS_Description', {_ns(desc(obj))}, N'SCHEMA', {_ns(sch)}, "
                       f"N'{level1}', {_ns(obj.name)};")
        for c in obj.columns:
            if desc(c):
                out.append(f"EXEC sp_addextendedproperty N'MS_Description', {_ns(desc(c))}, N'SCHEMA', {_ns(sch)}, "
                           f"N'{level1}', {_ns(obj.name)}, N'COLUMN', {_ns(c.name)};")
    return out


def _view_ddl(schema_name: str | None, v: View, dialect: SourceType | None) -> list[str]:
    out: list[str] = []
    if line := _doc_line(v):
        out.append(f"-- {line}")
    has_comment_syntax = dialect in COMMENT_ON_DIALECTS | EXTENDED_PROPERTY_DIALECTS
    if not v.definition:
        out.append(f"-- View {_qn(schema_name, v.name)}: definition not extracted (set include_view_definitions=true)")
        out += _sql_comment_lines(desc(v))
        out += [f"--   {c.name}: {desc(c)}" for c in v.columns if desc(c)]
        return out
    if not has_comment_syntax:
        out += _sql_comment_lines(desc(v))
        out += [f"--   {c.name}: {desc(c)}" for c in v.columns if desc(c)]
    d = v.definition.strip().rstrip(";")
    if d.upper().startswith("CREATE"):
        out.append(d + ";")
    else:
        kind = "MATERIALIZED VIEW" if v.materialized else "VIEW"
        out.append(f"CREATE {kind} {_qn(schema_name, v.name)} AS\n{d};")
    out += _object_comments(schema_name, v, dialect, "VIEW")
    return out


def to_sql(schema: DatabaseSchema) -> str:
    lines = [f"-- Schema extracted from {schema.source_type.value if schema.source_type else 'several'} "
             f"database{'s' if len(schema.sources) > 1 else ''} '{schema.database}'",
             f"-- Extracted at: {schema.extracted_at.isoformat()}",
             "-- Column types are the source's native types; DDL targets each source's dialect.",
             "-- Descriptions are written with the dialect's comment syntax (COMMENT ON, COMMENT '...',",
             "-- sp_addextendedproperty) or as SQL comments where the dialect has none.", ""]
    if not schema.sources:
        lines.insert(1, f"-- Server version: {schema.server_version or 'unknown'}")
    for source, namespaces in _groups(schema):
        info = next((s for s in schema.sources if s.name == source), None)
        dialect = info.source_type if info else schema.source_type
        if source:
            lines += [f"-- {'=' * 70}",
                      f"-- Source: {source}  ({dialect.value if dialect else '?'}, database "
                      f"'{info.database if info else ''}', version {info.server_version if info else ''})",
                      f"-- {'=' * 70}", ""]
        if dialect == SourceType.MONGODB:
            lines += ["-- DDL is not applicable to document databases.",
                      "-- Use the json, yaml, markdown or dbml formats for MongoDB sources.", ""]
            continue
        if dialect in SAAS_SOURCES:
            lines += [f"-- {dialect.value.capitalize()} objects as ANSI DDL, e.g. for warehouse landing tables.",
                      "-- Types are mapped; each column's native type is in its comment.", ""]
        default_ns = info.default_namespace if info else schema.default_namespace
        for ns in namespaces:
            original = ns.schema_name or ns.name
            sqlite = dialect == SourceType.SQLITE
            schema_name = None if sqlite else original
            if original and not sqlite:
                lines.append(f"-- ----- Schema {original} -----")
                if original != default_ns:
                    lines.append(f"CREATE SCHEMA IF NOT EXISTS {_q(original)};")
                lines.append("")
            for t in ns.tables:
                lines += _table_ddl(schema_name, t, dialect, qualify_refs=not sqlite)
                lines.append("")
            for v in ns.views:
                lines += _view_ddl(schema_name, v, dialect)
                lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- Markdown

def _md(value) -> str:
    return "" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


def display_width(text: str) -> int:
    """Width in a monospace font: wide/full-width chars count 2, combining marks 0."""
    width = 0
    for ch in text:
        if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def md_table(headers: list[str], rows: list[list[str]], align: list[str] | None = None) -> list[str]:
    """Pipe table with every column padded to a fixed width, so it lines up in plain text too."""
    cells = [[_md(h) for h in headers]] + [[_md(c) for c in r] for r in rows]
    widths = [max(3, *(display_width(r[i]) for r in cells)) for i in range(len(headers))]
    align = align or ["l"] * len(headers)

    def fmt(row: list[str]) -> str:
        out = []
        for i, cell in enumerate(row):
            pad = " " * (widths[i] - display_width(cell))
            out.append(pad + cell if align[i] == "r" else cell + pad)
        return "| " + " | ".join(out) + " |"

    rule = "| " + " | ".join(("-" * (w - 1) + ":") if a == "r" else "-" * w for w, a in zip(widths, align)) + " |"
    return [fmt(cells[0]), rule] + [fmt(r) for r in cells[1:]]


def _meta(obj) -> list[str]:
    bits = []
    if getattr(obj, "business_name", None):
        bits.append(f"**Business name:** {obj.business_name}")
    if getattr(obj, "classification", None):
        bits.append(f"**Classification:** {obj.classification}")
    if getattr(obj, "tags", None):
        bits.append(f"**Tags:** {', '.join(obj.tags)}")
    return [" · ".join(bits), ""] if bits else []


def _optional_cols(columns) -> tuple[bool, bool]:
    return any(c.business_name for c in columns), any(c.classification or c.tags for c in columns)


def _class_text(c) -> str:
    return ", ".join(x for x in [c.classification, *c.tags] if x)


def _columns_table(t: Table | View, mongo: bool, is_view: bool) -> list[str]:
    show_bn, show_cls = _optional_cols(t.columns)
    if mongo:
        headers = ["#", "Field"] + (["Business Name"] if show_bn else []) + ["Types", "Presence", "Nullable",
                                                                              "Description"]
        headers += ["Classification"] if show_cls else []
        align = ["r", "l"] + (["l"] if show_bn else []) + ["l", "r", "l", "l"] + (["l"] if show_cls else [])
        rows = []
        for c in t.columns:
            row = [str(c.ordinal), f"`{c.name}`"] + ([c.business_name or ""] if show_bn else [])
            row += [c.data_type, f"{c.extras.get('presence_ratio', 0):.0%}", "yes" if c.nullable else "no",
                    desc(c) or ""]
            row += [_class_text(c)] if show_cls else []
            rows.append(row)
        return md_table(headers, rows, align)

    fk_map = {c: fk for fk in getattr(t, "foreign_keys", []) for c in fk.columns}
    pk = getattr(t, "primary_key", [])
    headers = ["#", "Column"] + (["Business Name"] if show_bn else []) + ["Type", "Nullable"]
    headers += ([] if is_view else ["Default", "Keys"]) + ["Description"] + (["Classification"] if show_cls else [])
    align = ["r"] + ["l"] * (len(headers) - 1)
    rows = []
    for c in t.columns:
        keys = []
        if c.name in pk:
            keys.append("PK")
        if c.name in fk_map:
            fk = fk_map[c.name]
            ref = f"{fk.referred_schema + '.' if fk.referred_schema else ''}{fk.referred_table}"
            keys.append(f"FK -> {ref}({', '.join(fk.referred_columns)})")
        if c.autoincrement:
            keys.append("auto-increment")
        if vt := _values_text(c):
            keys.append(vt)
        row = [str(c.ordinal), f"`{c.name}`"] + ([c.business_name or ""] if show_bn else [])
        row += [c.data_type, "yes" if c.nullable else "no"]
        row += [] if is_view else ["" if c.default is None else c.default, "; ".join(keys)]
        row += [desc(c) or ""] + ([_class_text(c)] if show_cls else [])
        rows.append(row)
    return md_table(headers, rows, align)


def to_markdown(schema: DatabaseSchema) -> str:
    s = schema.summary()
    multi = len(schema.sources) > 1
    objs = [o for ns in schema.namespaces for o in (*ns.tables, *ns.views)]
    cols = [c for o in objs for c in o.columns]
    described = sum(1 for c in cols if desc(c))
    out = [f"# Schema: {schema.database or '(default)'}", ""]
    if not multi:
        st = schema.source_type.value if schema.source_type else ""
        out.append(f"- **Source:** {st} {schema.server_version or ''}".rstrip())
    out += [f"- **Extracted:** {schema.extracted_at.strftime('%Y-%m-%d %H:%M:%S %Z')}",
            f"- **Contents:** {s['namespaces']} schema(s), {s['tables']} table(s), {s['views']} view(s), "
            f"{s['columns']} column(s), {s['foreign_keys']} foreign key(s)",
            f"- **Described:** {sum(1 for o in objs if desc(o))} of {len(objs)} tables/views, "
            f"{described} of {len(cols)} columns", ""]
    if multi:
        out += ["## Sources", ""]
        out += md_table(["Source", "Type", "Database", "Version", "Schemas", "Tables", "Views"],
                        [[i.name, i.source_type.value, i.database or "", i.server_version or "",
                          str(sum(1 for ns in schema.namespaces if ns.source == i.name)),
                          str(sum(len(ns.tables) for ns in schema.namespaces if ns.source == i.name)),
                          str(sum(len(ns.views) for ns in schema.namespaces if ns.source == i.name))]
                         for i in schema.sources], ["l", "l", "l", "l", "r", "r", "r"])
        out.append("")

    for source, namespaces in _groups(schema):
        mongo = _source_type(schema, namespaces[0]) == SourceType.MONGODB if namespaces else False
        if source:
            info = next(i for i in schema.sources if i.name == source)
            out += [f"# Source `{source}`", "", f"{info.source_type.value} · database `{info.database}`"
                    + (f" · version {info.server_version}" if info.server_version else ""), ""]
        for ns in namespaces:
            out += [f"## Schema `{ns.schema_name or ns.name}`" if source else f"## Schema `{ns.name}`", ""]
            for t in ns.tables:
                out += [f"### Table `{t.name}`", ""] + _meta(t)
                if desc(t):
                    out += [desc(t), ""]
                if mongo and "estimated_document_count" in t.extras:
                    out += [f"Estimated documents: {t.extras['estimated_document_count']:,}", ""]
                out += _columns_table(t, mongo, False) + [""]
                if rel := _rel_text(t):
                    out += [f"**Associations:** {rel}", ""]
                if t.indexes:
                    out.append("**Indexes:** " + "; ".join(
                        f"`{ix.name}` ({', '.join(ix.columns)}){' unique' if ix.unique else ''}" for ix in t.indexes))
                    out.append("")
                if t.check_constraints:
                    out.append("**Checks:** " + "; ".join(f"`{_md(ck.expression)}`" for ck in t.check_constraints))
                    out.append("")
            for v in ns.views:
                kind = "Materialized view" if v.materialized else "View"
                out += [f"### {kind} `{v.name}`", ""] + _meta(v)
                if desc(v):
                    out += [desc(v), ""]
                out += _columns_table(v, mongo, True) + [""]
                if v.definition:
                    out += ["```sql", v.definition.strip(), "```", ""]
    if schema.warnings:
        out += ["## Extraction warnings", ""] + [f"- {_md(w)}" for w in schema.warnings] + [""]
    return "\n".join(out)


# --------------------------------------------------------------------------- DBML (dbdiagram.io)

def _dq(name: str) -> str:
    return '"' + name.replace('"', '\\"') + '"'


def _note(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ") + "'"


def _dbml_table(ns: str | None, name: str) -> str:
    return f"{_dq(ns)}.{_dq(name)}" if ns else _dq(name)


def _dbml_note(obj) -> str | None:
    parts = [p for p in (getattr(obj, "business_name", None), desc(obj)) if p]
    text = " — ".join(parts)
    if getattr(obj, "classification", None) or getattr(obj, "tags", None):
        text += f" [{_class_text(obj)}]"
    return text.strip() or None


def to_dbml(schema: DatabaseSchema) -> str:
    db_type = schema.source_type.value if schema.source_type else "mixed"
    out = [f"Project {_dq(schema.database or 'database')} {{",
           f"  database_type: '{db_type}'",
           f"  Note: {_note(f'Extracted {schema.extracted_at.isoformat()}')}",
           "}", ""]
    refs = []
    seen_pairs: set = set()
    for ns in schema.namespaces:
        for t in [*ns.tables, *ns.views]:
            is_view = isinstance(t, View)
            header = f"Table {_dbml_table(ns.name, t.name)}"
            note = _dbml_note(t)
            if is_view:
                note = f"VIEW{': ' + note if note else ''}"
            if note:
                header += f" [note: {_note(note)}]"
            out.append(header + " {")
            pk = [] if is_view else t.primary_key
            for c in t.columns:
                settings = []
                if len(pk) == 1 and c.name == pk[0]:
                    settings.append("pk")
                if not c.nullable:
                    settings.append("not null")
                if c.autoincrement:
                    settings.append("increment")
                if c.default is not None:
                    settings.append(f"default: `{c.default.replace('`', '')}`")
                if n := _dbml_note(c):
                    settings.append(f"note: {_note(n)}")
                out.append(f"  {_dq(c.name)} {_dq(c.data_type)}" + (f" [{', '.join(settings)}]" if settings else ""))
            idx_lines = []
            if len(pk) > 1:
                idx_lines.append(f"    ({', '.join(map(_dq, pk))}) [pk]")
            for ix in ([] if is_view else t.indexes):
                if not ix.columns or ix.columns == pk:
                    continue
                opts = (["unique"] if ix.unique else []) + ([f"name: {_note(ix.name)}"] if ix.name else [])
                cols = ", ".join(f"`{c}`" if "(" in c else _dq(c) for c in ix.columns)
                idx_lines.append(f"    ({cols})" + (f" [{', '.join(opts)}]" if opts else ""))
            if idx_lines:
                out += ["", "  indexes {"] + idx_lines + ["  }"]
            out += ["}", ""]
            for fk in ([] if is_view else t.foreign_keys):
                src = f"{_dbml_table(ns.name, t.name)}.({', '.join(map(_dq, fk.columns))})"
                dst = (f"{_dbml_table(fk.referred_schema or ns.name, fk.referred_table)}."
                       f"({', '.join(map(_dq, fk.referred_columns))})")
                actions = []
                if fk.on_delete:
                    actions.append(f"delete: {fk.on_delete.lower()}")
                if fk.on_update:
                    actions.append(f"update: {fk.on_update.lower()}")
                refs.append(f"Ref: {src} > {dst}" + (f" [{', '.join(actions)}]" if actions else ""))
            for r in ([] if is_view else t.relationships):
                pair = tuple(sorted([(ns.name, t.name), (r.target_schema or ns.name, r.target_table)]))
                target = next((x for n2 in schema.namespaces if n2.name == (r.target_schema or ns.name)
                               for x in n2.tables if x.name == r.target_table), None)
                if pair in seen_pairs or target is None or len(t.primary_key) != 1 or len(target.primary_key) != 1:
                    continue
                seen_pairs.add(pair)
                refs.append(f"Ref: {_dbml_table(ns.name, t.name)}.{_dq(t.primary_key[0])} <> "
                            f"{_dbml_table(r.target_schema or ns.name, r.target_table)}.{_dq(target.primary_key[0])}"
                            + (f"  // {', '.join(r.labels)}" if r.labels and r.labels != ["Unlabelled"] else ""))
    return "\n".join(out + refs + [""])


_RENDERERS = {
    OutputFormat.JSON: to_json,
    OutputFormat.YAML: to_yaml,
    OutputFormat.SQL: to_sql,
    OutputFormat.MARKDOWN: to_markdown,
    OutputFormat.DBML: to_dbml,
}
