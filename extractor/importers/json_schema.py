"""JSON Schema (draft-04 to 2020-12) and OpenAPI / Swagger component schemas -> DatabaseSchema.

Mapping
- each object schema (a root object, an entry in $defs / definitions, or OpenAPI components.schemas) -> a table
- scalar properties -> columns; JSON types and formats -> SQL-style types (string+date-time -> TIMESTAMP, ...)
- required -> NOT NULL; description -> comment; title -> business name; enum -> allowed values; default kept
- nested inline objects -> flattened columns (address.city); arrays of scalars -> ARRAY columns
- a property that $refs another object -> a <prop>_id style foreign key column to that table's key
- an array of $ref objects -> a one-to-many link: a foreign key back to this table is added on the child table
- keys: x-primary-key / primaryKey lists, else a property named id, <table>_id or with format uuid + "identifier"
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..models import Column, DatabaseSchema, ForeignKey, Namespace, SourceType, Table

FORMAT_TYPES = {"date-time": ("TIMESTAMP", "DATETIME"), "date": ("DATE", "DATE"), "time": ("TIME", "TIME"),
                "uuid": ("UUID", "UUID"), "email": ("VARCHAR(320)", "STRING"), "uri": ("VARCHAR(2048)", "STRING"),
                "int32": ("INTEGER", "INTEGER"), "int64": ("BIGINT", "BIGINTEGER"), "float": ("REAL", "FLOAT"),
                "double": ("DOUBLE PRECISION", "FLOAT"), "byte": ("BYTEA", "LARGEBINARY"),
                "binary": ("BYTEA", "LARGEBINARY"), "decimal": ("DECIMAL", "NUMERIC")}
JSON_TYPES = {"string": ("VARCHAR", "STRING"), "integer": ("BIGINT", "BIGINTEGER"), "number": ("NUMERIC", "NUMERIC"),
              "boolean": ("BOOLEAN", "BOOLEAN"), "object": ("JSON", "JSON"), "array": ("JSON", "ARRAY"),
              "null": ("VARCHAR", "STRING")}
MAX_FLATTEN_DEPTH = 3


def looks_like_json_schema(doc: Any) -> bool:
    if not isinstance(doc, dict):
        return False
    if "$schema" in doc and "json-schema" in str(doc["$schema"]):
        return True
    if "openapi" in doc or "swagger" in doc:
        return True
    if any(k in doc for k in ("$defs", "definitions")):
        return True
    return doc.get("type") == "object" and isinstance(doc.get("properties"), dict) and "namespaces" not in doc


def _snake(name: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace("-", "_").replace(" ", "_")
    return re.sub(r"_+", "_", s).lower().strip("_") or name


class _Importer:
    def __init__(self, doc: dict, root_name: str):
        self.doc, self.root_name = doc, root_name
        self.defs: dict[str, dict] = {}
        self.tables: dict[str, Table] = {}
        self.warnings: list[str] = []
        self.child_links: list[tuple[str, str, str]] = []      # (parent table, child table, property)
        self.filled: set[int] = set()
        self.embedded: set[str] = set()          # keyless definitions used as value objects (flattened)

    # -------------------------------------------------------------- refs
    def resolve(self, ref: str) -> tuple[str | None, dict | None]:
        if not ref.startswith("#/"):
            self.warnings.append(f"External $ref not followed: {ref}")
            return None, None
        node: Any = self.doc
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            node = node.get(part) if isinstance(node, dict) else None
        name = ref.rsplit("/", 1)[-1]
        return (name, node) if isinstance(node, dict) else (None, None)

    def merged(self, schema: dict) -> dict:
        """Fold allOf parts (and a single $ref with siblings) into one object schema."""
        if "allOf" not in schema:
            return schema
        out: dict = {k: v for k, v in schema.items() if k != "allOf"}
        props, required = dict(out.get("properties", {})), list(out.get("required", []))
        for part in schema["allOf"]:
            if "$ref" in part:
                _, part = self.resolve(part["$ref"])
                part = part or {}
            part = self.merged(part)
            props.update(part.get("properties", {}))
            required += part.get("required", [])
            for k in ("description", "title", "x-primary-key", "primaryKey"):
                out.setdefault(k, part.get(k))
        out["properties"], out["required"], out["type"] = props, required, "object"
        return out

    @staticmethod
    def is_object(schema: dict) -> bool:
        t = schema.get("type")
        return t == "object" or (isinstance(t, list) and "object" in t) or ("properties" in schema and not t)

    # -------------------------------------------------------------- build
    def run(self) -> list[Table]:
        doc = self.doc
        sources = {}
        for key in ("$defs", "definitions"):
            sources.update(doc.get(key) or {})
        sources.update(((doc.get("components") or {}).get("schemas")) or {})
        for name, schema in sources.items():
            if isinstance(schema, dict):
                self.defs[name] = schema
        if self.is_object(doc) and doc.get("properties"):
            self.defs.setdefault(doc.get("title") or self.root_name, doc)
        for name, schema in self.defs.items():
            schema = self.merged(schema)
            if self.is_object(schema):
                self.tables[name] = Table(name=_snake(name))
        if not self.tables:
            raise ValueError("No object schemas found (expected properties, $defs, definitions or components.schemas)")
        for name, schema in self.defs.items():
            if name in self.tables:
                self.fill(self.tables[name], self.merged(schema))
        root = self.doc.get("title") or self.root_name
        for name in self.embedded:                   # keyless value objects live on as flattened columns only
            if name != root and not self.tables[name].primary_key and not any(
                    c == name for _, c, _ in self.child_links):
                del self.tables[name]
        for parent, child, prop in self.child_links:
            p, c = self.tables[parent], self.tables[child]
            if p.primary_key and not any(fk.referred_table == p.name for fk in c.foreign_keys):
                col = f"{p.name}_{p.primary_key[0]}" if p.primary_key[0] == "id" else p.primary_key[0]
                if not any(x.name == col for x in c.columns):
                    pk_col = next(x for x in p.columns if x.name == p.primary_key[0])
                    c.columns.append(Column(name=col, ordinal=len(c.columns) + 1, data_type=pk_col.data_type,
                                            generic_type=pk_col.generic_type, nullable=True,
                                            comment=f"Links to the {p.name} that lists it in '{prop}'",
                                            extras={"derived_from": "json-schema array"}))
                c.foreign_keys.append(ForeignKey(columns=[col], referred_table=p.name, referred_columns=p.primary_key))
        return list(self.tables.values())

    def column_type(self, schema: dict) -> tuple[str, str]:
        fmt = schema.get("format")
        types = schema.get("type")
        t = next((x for x in types if x != "null"), "string") if isinstance(types, list) else (types or "string")
        if fmt in FORMAT_TYPES:
            return FORMAT_TYPES[fmt]
        sql, generic = JSON_TYPES.get(t, ("VARCHAR", "STRING"))
        if t == "string" and schema.get("maxLength"):
            sql = f"VARCHAR({schema['maxLength']})"
        if t == "number" and schema.get("multipleOf") in (0.01, "0.01"):
            sql = "NUMERIC(18,2)"
        if t == "integer" and isinstance(schema.get("maximum"), int) and schema["maximum"] <= 2_147_483_647:
            sql, generic = "INTEGER", "INTEGER"
        return sql, generic

    def fill(self, table: Table, schema: dict) -> None:
        if id(table) in self.filled:           # already filled (reached first through a $ref)
            return
        self.filled.add(id(table))
        table.comment = schema.get("description")
        table.business_name = schema.get("title") if schema.get("title") and _snake(schema["title"]) != table.name else None
        required = set(schema.get("required") or [])
        self.add_props(table, schema.get("properties") or {}, required, prefix="", depth=0)
        pk = schema.get("x-primary-key") or schema.get("primaryKey")
        if isinstance(pk, str):
            pk = [pk]
        names = [c.name for c in table.columns]
        if pk:
            table.primary_key = [p for p in pk if p in names]
        else:
            guess = next((n for n in ("id", f"{table.name}_id") if n in names), None)
            if guess is None:
                guess = next((c.name for c in table.columns if c.data_type == "UUID"
                              and "identifier" in (c.comment or "").lower()), None)
            table.primary_key = [guess] if guess else []
        for c in table.columns:
            if c.name in table.primary_key:
                c.nullable = False

    def add_props(self, table: Table, props: dict, required: set, prefix: str, depth: int) -> None:
        for prop, raw in props.items():
            if not isinstance(raw, dict):
                continue
            name = f"{prefix}{prop}"
            sub = raw
            if "$ref" in raw:
                ref_name, target = self.resolve(raw["$ref"])
                if ref_name in self.tables and self.keyed(ref_name):
                    self.ref_column(table, name, ref_name, prop in required, raw.get("description"))
                    continue
                if ref_name in self.tables:
                    self.embedded.add(ref_name)          # a value object such as Address: flatten it here
                sub = {**self.merged(target or {}), **{k: v for k, v in raw.items() if k != "$ref"}}
            for key in ("oneOf", "anyOf"):           # nullable wrappers: [{$ref}, {type: null}]
                options = [o for o in sub.get(key, []) if o.get("type") != "null"]
                if len(options) == 1:
                    inner = options[0]
                    if "$ref" in inner and inner["$ref"].rsplit("/", 1)[-1] in self.tables \
                            and self.keyed(inner["$ref"].rsplit("/", 1)[-1]):
                        self.ref_column(table, name, inner["$ref"].rsplit("/", 1)[-1], False, sub.get("description"))
                        sub = None
                        break
                    if "$ref" in inner:
                        ref_name, target = self.resolve(inner["$ref"])
                        if ref_name in self.tables:
                            self.embedded.add(ref_name)
                        inner = self.merged(target or {})
                    sub = {**inner, **{k: v for k, v in sub.items() if k != key}}
            if sub is None:
                continue
            sub = self.merged(sub)
            if self.is_object(sub) and sub.get("properties") and depth < MAX_FLATTEN_DEPTH:
                self.add_props(table, sub["properties"], set(sub.get("required") or []) if prop in required else set(),
                               prefix=f"{name}.", depth=depth + 1)
                continue
            if sub.get("type") == "array" and isinstance(sub.get("items"), dict) and "$ref" in sub["items"]:
                child = sub["items"]["$ref"].rsplit("/", 1)[-1]
                parent = next((k for k, t in self.tables.items() if t is table), None)
                if child in self.tables and parent:
                    self.child_links.append((parent, child, name))
                    continue
            sql, generic = self.column_type(sub)
            if sub.get("type") == "array" and isinstance(sub.get("items"), dict) and sub["items"].get("type") in (
                    "string", "integer", "number", "boolean"):
                inner, _ = self.column_type(sub["items"])
                sql, generic = f"{inner}[]", "ARRAY"
            types = sub.get("type")
            nullable = prop not in required or (isinstance(types, list) and "null" in types)
            col = Column(name=name, ordinal=len(table.columns) + 1, data_type=sql, generic_type=generic,
                         nullable=nullable, comment=sub.get("description"),
                         default=json.dumps(sub["default"]) if "default" in sub else None)
            if sub.get("title"):
                col.business_name = sub["title"]
            if isinstance(sub.get("enum"), list):
                col.extras["allowed_values"] = [str(v) for v in sub["enum"] if v is not None]
            if sub.get("format"):
                col.extras["json_format"] = sub["format"]
            if sub.get("pattern"):
                col.extras["pattern"] = sub["pattern"]
            table.columns.append(col)

    def keyed(self, ref_name: str) -> bool:
        self.fill(self.tables[ref_name], self.merged(self.defs[ref_name]))
        return bool(self.tables[ref_name].primary_key)

    def ref_column(self, table: Table, name: str, ref_name: str, required: bool, description: str | None) -> None:
        target = self.tables[ref_name]
        target_schema = self.merged(self.defs[ref_name])
        self.fill(target, target_schema)             # no-op if done; needed to learn the target's key
        key = target.primary_key[0] if target.primary_key else "id"
        key_col = next((c for c in target.columns if c.name == key), None)
        col_name = name if name.endswith(("_id", "Id")) else f"{name}_{key}"
        table.columns.append(Column(name=col_name, ordinal=len(table.columns) + 1,
                                    data_type=key_col.data_type if key_col else "VARCHAR",
                                    generic_type=key_col.generic_type if key_col else "STRING",
                                    nullable=not required, comment=description,
                                    extras={"json_ref": ref_name}))
        table.foreign_keys.append(ForeignKey(columns=[col_name], referred_table=target.name, referred_columns=[key]))


def parse_json_schema(doc: dict, name: str = "root") -> DatabaseSchema:
    imp = _Importer(doc, name)
    # fill() is re-entrant through ref_column; reset columns filled early so order stays stable
    tables = imp.run()
    seen: set[int] = set()
    unique = [t for t in tables if not (id(t) in seen or seen.add(id(t)))]
    for t in unique:                                  # a table filled twice (via a ref) keeps one copy of each column
        cols, names = [], set()
        for c in t.columns:
            if c.name not in names:
                names.add(c.name)
                cols.append(c.model_copy(update={"ordinal": len(cols) + 1}))
        t.columns = cols
        fks, keys = [], set()
        for fk in t.foreign_keys:
            k = (tuple(fk.columns), fk.referred_table)
            if k not in keys:
                keys.add(k)
                fks.append(fk)
        t.foreign_keys = fks
    title = doc.get("title") or (doc.get("info") or {}).get("title") or name
    return DatabaseSchema(source_type=SourceType.FILE, database=title,
                          namespaces=[Namespace(name=None, tables=sorted(unique, key=lambda t: t.name))],
                          warnings=imp.warnings)
