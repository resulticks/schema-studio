"""DBML input (dbdiagram.io): Project, Table (columns, settings, indexes, notes), Ref, inline refs."""
from __future__ import annotations

import re

from ..models import DatabaseSchema, Index, Relationship, Table
from .common import (
    add_fk, clean_ident, ensure_namespace, new_column, renumber, split_classification, split_qualified,
)

IDENT = r'(?:"(?:[^"\\]|\\.)*"|`[^`]*`|[\w$]+)'
QUALIFIED = rf"{IDENT}(?:\s*\.\s*{IDENT})*"
SETTINGS = r"""\[(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|`[^`]*`|[^\]'"`])*\]"""   # quote-aware [...]
TABLE_HEAD = re.compile(rf"^\s*Table\s+({QUALIFIED})(?:\s+as\s+{IDENT})?\s*({SETTINGS})?\s*\{{", re.I | re.M)
M2M_LABELS = re.compile(r"^\s*Ref(?:\s+[\w\"]+)?\s*:\s*(.+?\s<>\s.+?)\s*//\s*(.+?)\s*$", re.I | re.M)
TRAILING_CLASS = re.compile(r"\s*\[([^\[\]]+)\]\s*$")
PROJECT_HEAD = re.compile(rf"^\s*Project\s+({IDENT})\s*\{{", re.I | re.M)
REF_LINE = re.compile(r"^\s*Ref(?:\s+[\w\"]+)?\s*:\s*(.+?)\s*$", re.I | re.M)
REF_BLOCK = re.compile(r"^\s*Ref(?:\s+[\w\"]+)?\s*\{([^}]*)\}", re.I | re.M)
COLUMN = re.compile(rf'^\s*({IDENT})\s+("(?:[^"\\]|\\.)*"|[^\s\[]+?(?:\([^)]*\))?(?:\[\])?)\s*(\[.*\])?\s*$')
NOTE = re.compile(r"""^\s*Note\s*:?\s*(?:'''(.*?)'''|'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""", re.I | re.S)
OPS = ("<>", "<", ">", "-")


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    out = []
    for line in text.splitlines():
        quote = None
        escaped = False
        for i, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if quote:
                if ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
            elif ch in "'\"`":
                quote = ch
            elif line.startswith("//", i):
                line = line[:i]
                break
        out.append(line)
    return "\n".join(out)


def _block(text: str, start: int) -> tuple[str, int]:
    """Return the body of the {...} block whose '{' is at text[start-1]; respects quotes."""
    depth, i, quote = 1, start, None
    while i < len(text):
        ch = text[i]
        if quote and ch == "\\":
            i += 2                      # skip escaped character inside a string
            continue
        if quote:
            if text.startswith("'''", i) and quote == "'''":
                quote, i = None, i + 3
                continue
            if ch == quote and quote != "'''":
                quote = None
        elif text.startswith("'''", i):
            quote, i = "'''", i + 3
            continue
        elif ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    raise ValueError("Unbalanced braces in DBML")


def _split_settings(s: str) -> list[str]:
    s = s.strip()[1:-1] if s else ""
    parts, buf, quote = [], "", None
    for ch in s:
        if quote:
            buf += ch
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote, buf = ch, buf + ch
        elif ch == ",":
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts


def _unquote(v: str) -> str:
    v = v.strip()
    if v[:3] == "'''" and v[-3:] == "'''":
        return v[3:-3]
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"`":
        return v[1:-1].replace("\\'", "'").replace('\\"', '"')
    return v


def _endpoint(text: str) -> tuple[str | None, str, list[str]]:
    text = text.strip()
    if ".(" in text.replace(" ", ""):
        idx = text.rfind("(")
        table_part = text[:idx].rstrip().rstrip(".")
        cols = [clean_ident(c) for c in text[idx + 1:text.rfind(")")].split(",") if c.strip()]
    else:
        parts = split_qualified(text)
        table_part, cols = ".".join(f'"{p}"' for p in parts[:-1]), [parts[-1]]
    tparts = split_qualified(table_part)
    return (tparts[-2] if len(tparts) > 1 else None), tparts[-1], cols


def _split_ref(expr: str) -> tuple[str, str, str] | None:
    expr = re.sub(r"\[[^\]]*\]\s*$", "", expr).strip()
    for op in OPS:
        m = re.search(rf"\s{re.escape(op)}\s", expr)
        if m:
            return expr[:m.start()], op, expr[m.end():]
    return None


def apply_note(obj, note: str) -> None:
    """Schema Extractor notes: "Business name — description [Classification, tag, tag]"; views start with "VIEW"."""
    note = note.strip()
    if re.match(r"^(MATERIALIZED )?VIEW\b", note):
        if hasattr(obj, "is_view"):
            obj.is_view = True
        note = re.sub(r"^(MATERIALIZED )?VIEW:?\s*", "", note)
    if m := TRAILING_CLASS.search(note):
        obj.classification, obj.tags = split_classification(m.group(1))
        note = note[:m.start()].strip()
    if " — " in note:
        obj.business_name, note = (x.strip() for x in note.split(" — ", 1))
    obj.comment = note or None


def parse_dbml(text: str) -> DatabaseSchema:
    m2m_labels = {re.sub(r"\s+", " ", m.group(1)): [x.strip() for x in m.group(2).split(",") if x.strip()]
                  for m in M2M_LABELS.finditer(text)}
    text = _strip_comments(text)
    schema = DatabaseSchema(source_type="dbml")
    if m := PROJECT_HEAD.search(text):
        schema.database = clean_ident(m.group(1))
    pending_refs: list[tuple[str, str, str, str]] = []   # (left, op, right, settings)

    for m in TABLE_HEAD.finditer(text):
        body, _ = _block(text, m.end())
        parts = split_qualified(m.group(1))
        ns = ensure_namespace(schema, parts[-2] if len(parts) > 1 else None)
        if ns.name and "." in ns.name and not ns.source:      # multi-source catalog: "source.schema"
            ns.source, ns.schema_name = ns.name.split(".", 1)
        table = Table(name=parts[-1])
        for s in _split_settings(m.group(2) or ""):
            if s.lower().startswith("note:"):
                apply_note(table, _unquote(s.split(":", 1)[1]))
        _parse_table_body(body, table, ns.name, pending_refs)
        renumber(table)
        ns.tables.append(table)

    for m in REF_LINE.finditer(text):
        settings = m.group(1)[m.group(1).rfind("["):] if m.group(1).rstrip().endswith("]") else ""
        if sp := _split_ref(m.group(1)):
            pending_refs.append((*sp, settings))
    for m in REF_BLOCK.finditer(text):
        for line in m.group(1).splitlines():
            if line.strip() and (sp := _split_ref(line)):
                pending_refs.append((*sp, ""))

    for left, op, right, settings in pending_refs:
        labels = m2m_labels.get(re.sub(r"\s+", " ", f"{left.strip()} {op} {right.strip()}"))
        _apply_ref(schema, left, op, right, settings, labels)
    if sources := sorted({ns.source for ns in schema.namespaces if ns.source}):
        from ..models import SourceInfo
        schema.sources = [SourceInfo(name=x) for x in sources]
    if not schema.all_tables():
        raise ValueError("No Table blocks found in DBML")
    return schema


def _extract_blocks(body: str, keyword: str) -> tuple[str, list[str]]:
    """Pull out nested 'keyword { ... }' blocks (brace-matched), returning the remaining body."""
    blocks = []
    while m := re.search(rf"(?im)^\s*{keyword}\s*\{{", body):
        inner, end = _block(body, m.end())
        blocks.append(inner)
        body = body[:m.start()] + "\n" + body[end:]
    return body, blocks


def _parse_table_body(body: str, table: Table, ns_name: str | None, refs: list) -> None:
    body, index_blocks = _extract_blocks(body, "indexes")
    for block in index_blocks:
        for entry in block.splitlines():
            _parse_index(entry, table)
    body, note_blocks = _extract_blocks(body, "Note")
    for block in note_blocks:
        if n := NOTE.match("Note: " + block.strip()):
            table.comment = next(g for g in n.groups() if g is not None).strip()
    i = 0
    lines = body.split("\n")
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        low = line.lower()
        if low.startswith("note"):
            note_text = line
            if "'''" in line and line.count("'''") == 1:
                while i < len(lines):
                    note_text += "\n" + lines[i]
                    i += 1
                    if "'''" in lines[i - 1]:
                        break
            if n := NOTE.match(note_text):
                table.comment = next(g for g in n.groups() if g is not None).strip()
            continue
        m = COLUMN.match(line)
        if not m:
            continue
        col = new_column(m.group(1), _unquote(m.group(2)), True)
        for s in _split_settings(m.group(3) or ""):
            sl = s.lower()
            if sl in ("pk", "primary key"):
                table.primary_key.append(col.name)
                col.nullable = False
            elif sl == "not null":
                col.nullable = False
            elif sl == "null":
                col.nullable = True
            elif sl == "increment":
                col.autoincrement = True
            elif sl == "unique":
                table.indexes.append(Index(columns=[col.name], unique=True))
            elif sl.startswith("default:"):
                col.default = _unquote(s.split(":", 1)[1])
            elif sl.startswith("note:"):
                apply_note(col, _unquote(s.split(":", 1)[1]))
            elif sl.startswith("ref:"):
                expr = s.split(":", 1)[1].strip()
                op = next((o for o in OPS if expr.startswith(o)), None)
                if op:
                    me = ".".join(f'"{p}"' for p in ([ns_name] if ns_name else []) + [table.name, col.name])
                    refs.append((me, op, expr[len(op):].strip(), ""))
        table.columns.append(col)


def _parse_index(line: str, table: Table) -> None:
    line = line.strip()
    if not line:
        return
    settings = ""
    if line.endswith("]") and "[" in line:
        settings = line[line.rfind("["):]
        line = line[:line.rfind("[")].strip()
    cols = [clean_ident(c) for c in line.strip("()").split(",")] if line.startswith("(") else [clean_ident(line)]
    opts = [s.lower() for s in _split_settings(settings)]
    if "pk" in opts:
        table.primary_key = cols
        return
    name = next((_unquote(s.split(":", 1)[1]) for s in _split_settings(settings) if s.lower().startswith("name:")), None)
    table.indexes.append(Index(name=name, columns=cols, unique="unique" in opts))


def _apply_ref(schema: DatabaseSchema, left: str, op: str, right: str, settings: str,
               labels: list[str] | None = None) -> None:
    a, b = _endpoint(left), _endpoint(right)
    if op == "<":
        a, b = b, a           # a < b  means b references a
    elif op == "<>":          # many-to-many association (CRM objects); kept as a relationship both ways
        ha, hb = schema.find_table(a[1], a[0]), schema.find_table(b[1], b[0])
        if not ha or not hb:
            schema.warnings.append(f"Many-to-many ref {left} <> {right}: table not found")
            return
        for (ns1, t1), (ns2, t2) in ((ha, hb), (hb, ha)):
            if not any(r.target_table == t2.name and r.target_schema == ns2.name for r in t1.relationships):
                t1.relationships.append(Relationship(target_schema=ns2.name, target_table=t2.name,
                                                     labels=labels or ["Unlabelled"]))
        return
    hit = schema.find_table(a[1], a[0])
    if not hit:
        schema.warnings.append(f"Ref source table not found: {left}")
        return
    actions = {k.strip().lower(): v.strip().upper() for k, v in
               (s.split(":", 1) for s in _split_settings(settings) if ":" in s)}
    add_fk(hit[1], a[2], b, on_delete=actions.get("delete"), on_update=actions.get("update"))
