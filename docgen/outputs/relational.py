"""Structured relational schema outputs: enriched JSON, ANSI DDL with comments, DBML with notes."""
from __future__ import annotations

import re

from ..models import SAAS_TYPES, SOURCE_LABELS, Column, DatabaseSchema, Table

_SAAS_SQL = [  # CRM field types -> portable SQL, used when the input has no extras.sql_type (Markdown / DBML)
    (r"(?:string|picklist|multipicklist|textarea|encryptedstring|combobox)\((\d+)\)", lambda m: f"VARCHAR({m[1]})"),
    (r"(?:id|reference)(?:\(\d+\))?", "VARCHAR(18)"),
    (r"(?:currency|double|percent|number)\((\d+),\s*(\d+)\)", lambda m: f"DECIMAL({m[1]},{m[2]})"),
    (r"(?:int|integer)(?:\(\d+\))?", "INTEGER"), (r"(?:long)(?:\(\d+\))?", "BIGINT"),
    (r"(?:boolean|bool)", "BOOLEAN"), (r"datetime", "TIMESTAMP"), (r"date", "DATE"), (r"time", "TIME"),
    (r"(?:email|phone|url|enumeration|phone_number)(?:\(\d+\))?", "VARCHAR(255)"),
    (r"(?:number|double|currency|percent)", "NUMERIC"), (r"(?:string|textarea|json|object_coordinates)", "VARCHAR(1000)"),
]


def sql_type(c: Column, source_type: str | None) -> str:
    """The column's type for DDL. CRM sources carry platform types (string(255), picklist) - map them."""
    if c.extras.get("sql_type"):
        return c.extras["sql_type"]
    if (source_type or "").lower() not in SAAS_TYPES:
        return c.data_type
    native = re.sub(r"\s*\([A-Za-z_ ]+\)$", "", c.data_type.strip())   # "enumeration (radio)" -> "enumeration"
    for pattern, out in _SAAS_SQL:
        if m := re.fullmatch(pattern, native, re.I):
            return out(m) if callable(out) else out
    return "VARCHAR(1000)"


def _labels(obj) -> str:
    bits = ([obj.classification] if obj.classification else []) + list(obj.tags or [])
    return ", ".join(bits)


def to_json(schema: DatabaseSchema) -> str:
    return schema.model_dump_json(indent=2)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _qn(ns: str | None, name: str) -> str:
    return f"{_q(ns)}.{_q(name)}" if ns else _q(name)


def _s(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def to_sql(schema: DatabaseSchema) -> str:
    out = [f"-- Relational schema for {schema.database or 'database'}",
           f"-- Documented: {schema.documented_at.isoformat() if schema.documented_at else ''} "
           f"via {schema.documentation.get('provider')} {schema.documentation.get('model') or ''}".rstrip(),
           "-- Types are as supplied by the source. Inferred foreign keys are emitted commented out at the end;",
           "-- review them before enabling.", ""]
    for src in schema.sources:
        out.append(f"-- Source {src.name}: {SOURCE_LABELS.get((src.source_type or '').lower(), src.source_type or '?')}"
                   + (f", {src.database}" if src.database else "") + (f", {src.server_version}" if src.server_version else ""))
    if schema.sources:
        out.append("")
    inferred: list[str] = []
    for ns in schema.namespaces:
        stype = schema.source_type_of(ns)
        saas = (stype or "").lower() in SAAS_TYPES
        if ns.name and ns.name not in ("main", "public", "dbo"):
            out += [f"CREATE SCHEMA IF NOT EXISTS {_q(ns.name)};", ""]
        for t in ns.tables:
            if t.is_view:
                out.append(f"-- View {_qn(ns.name, t.name)} ({len(t.columns)} columns) not recreated.")
                out.append("")
                continue
            if saas:
                out.append(f"-- {SOURCE_LABELS.get(stype.lower(), stype)} object: a landing table for its records; "
                           "CRM field types mapped to SQL.")
            for r in t.relationships:
                out.append(f"-- Association: {t.name} <-> {r.target_table} ({', '.join(r.labels)}); many-to-many, "
                           "needs a junction table")
            body = []
            for c in t.columns:
                line = f"    {_q(c.name)} {sql_type(c, stype)}"
                if not c.nullable:
                    line += " NOT NULL"
                if c.default is not None and not saas:
                    line += f" DEFAULT {c.default}"
                notes = [x for x in (_labels(c), ("values: " + ", ".join(c.extras["allowed_values"][:12])
                                                  if c.extras.get("allowed_values") else "")) if x]
                body.append(line + (f"  -- {'; '.join(notes)}" if notes else ""))
            if t.primary_key:
                body.append(f"    PRIMARY KEY ({', '.join(map(_q, t.primary_key))})"
                            + ("  -- inferred" if t.primary_key_inferred else ""))
            for fk in t.foreign_keys:
                stmt = (f"FOREIGN KEY ({', '.join(map(_q, fk.columns))}) REFERENCES "
                        f"{_qn(fk.referred_schema or ns.name, fk.referred_table)}"
                        + (f" ({', '.join(map(_q, fk.referred_columns))})" if fk.referred_columns else ""))
                if fk.on_delete:
                    stmt += f" ON DELETE {fk.on_delete}"
                if fk.inferred:
                    inferred.append(f"-- ALTER TABLE {_qn(ns.name, t.name)} ADD {stmt};  "
                                    f"-- confidence {fk.confidence:.2f}")
                else:
                    body.append(f"    {stmt}")
            out += [f"CREATE TABLE {_qn(ns.name, t.name)} (", _join(body), ");"]
            if t.description:
                out.append(f"COMMENT ON TABLE {_qn(ns.name, t.name)} IS {_s(t.description)};")
            if _labels(t):
                out.append(f"-- {t.name} classification / tags: {_labels(t)}")
            for c in t.columns:
                if c.description:
                    out.append(f"COMMENT ON COLUMN {_qn(ns.name, t.name)}.{_q(c.name)} IS {_s(c.description)};")
            out.append("")
    if inferred:
        out += ["-- ===== Inferred foreign keys (review, then uncomment) =====", *inferred, ""]
    return "\n".join(out)


def _join(lines: list[str]) -> str:
    """Comma-separate DDL lines, putting the comma before any trailing -- comment."""
    out = []
    for i, line in enumerate(lines):
        if i < len(lines) - 1:
            code, sep, comment = line.partition("  -- ")
            line = f"{code},{sep}{comment}" if sep else f"{line},"
        out.append(line)
    return "\n".join(out)


def _dq(name: str) -> str:
    return '"' + name.replace('"', '\\"') + '"'


def _note(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ") + "'"


def _dt(ns: str | None, t: str) -> str:
    return f"{_dq(ns)}.{_dq(t)}" if ns else _dq(t)


def _dbml_note(obj) -> str:
    """Same layout as Schema Extractor, so DocGen's DBML reads back in: "Name — description [Class, tag]"."""
    text = " — ".join(p for p in (obj.business_name, obj.description) if p)
    if _labels(obj):
        text += f" [{_labels(obj)}]"
    return text.strip()


def _dbml_table(ns_name: str | None, t: Table) -> list[str]:
    note = _dbml_note(t)
    if t.is_view:
        note = f"VIEW{': ' + note if note else ''}"
    out = [f"Table {_dt(ns_name, t.name)}" + (f" [note: {_note(note)}]" if note else "") + " {"]
    for c in t.columns:
        settings = []
        if len(t.primary_key) == 1 and c.name == t.primary_key[0]:
            settings.append("pk")
        if not c.nullable:
            settings.append("not null")
        if c.default is not None:
            settings.append(f"default: `{c.default.replace('`', '')}`")
        if note := _dbml_note(c):
            settings.append(f"note: {_note(note)}")
        out.append(f"  {_dq(c.name)} {_dq(c.data_type)}" + (f" [{', '.join(settings)}]" if settings else ""))
    if len(t.primary_key) > 1:
        out += ["", "  indexes {", f"    ({', '.join(map(_dq, t.primary_key))}) [pk]", "  }"]
    out.append("}")
    return out


def to_dbml(schema: DatabaseSchema) -> str:
    db_type = schema.source_type if not schema.is_multi_source() else "mixed"
    out = [f"Project {_dq(schema.database or 'database')} {{", f"  database_type: '{db_type or 'generic'}'", "}", ""]
    refs = []
    seen: set = set()
    for ns in schema.namespaces:
        for t in ns.tables:
            out += _dbml_table(ns.name, t) + [""]
            for r in t.relationships:
                hit = schema.find_table(r.target_table, r.target_schema or ns.name, ns.source)
                pair = tuple(sorted([(ns.name or "", t.name), (r.target_schema or ns.name or "", r.target_table)]))
                if not hit or pair in seen or len(t.primary_key) != 1 or len(hit[1].primary_key) != 1:
                    continue
                seen.add(pair)
                refs.append(f"Ref: {_dt(ns.name, t.name)}.{_dq(t.primary_key[0])} <> "
                            f"{_dt(r.target_schema or ns.name, r.target_table)}.{_dq(hit[1].primary_key[0])}"
                            + (f"  // {', '.join(r.labels)}" if r.labels and r.labels != ["Unlabelled"] else ""))
            for fk in t.foreign_keys:
                if not fk.referred_columns:
                    continue
                refs.append(f"Ref: {_dt(ns.name, t.name)}.({', '.join(map(_dq, fk.columns))}) > "
                            f"{_dt(fk.referred_schema or ns.name, fk.referred_table)}."
                            f"({', '.join(map(_dq, fk.referred_columns))})"
                            + ("  // inferred" if fk.inferred else ""))
    return "\n".join(out + refs + [""])
