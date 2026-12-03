"""SQL DDL files -> DatabaseSchema, for any dialect sqlglot reads (PostgreSQL, MySQL, SQL Server, Oracle, Snowflake,
BigQuery, Redshift, DuckDB, SQLite, ClickHouse, Spark, Hive, Teradata, ...).

Understood: CREATE SCHEMA / TABLE / VIEW / INDEX, column types, NOT NULL, DEFAULT, identity and AUTO_INCREMENT,
inline and table-level PRIMARY KEY / UNIQUE / FOREIGN KEY / CHECK, MySQL COMMENT clauses, COMMENT ON TABLE / COLUMN,
ALTER TABLE ... ADD CONSTRAINT, and view column names from the SELECT list. Everything else (GRANT, INSERT, SET,
procedures) is skipped with a count in the warnings.
"""
from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from ..models import (
    CheckConstraint, Column, DatabaseSchema, ForeignKey, Index, Namespace, SourceType, Table, UniqueConstraint, View,
)

DIALECTS = ["postgres", "mysql", "tsql", "oracle", "snowflake", "bigquery", "redshift", "duckdb", "sqlite",
            "clickhouse", "spark", "databricks", "hive", "trino", "presto", "teradata", "db2"]
DIALECT_ALIASES = {"postgresql": "postgres", "mssql": "tsql", "sqlserver": "tsql", "mariadb": "mysql",
                   "synapse": "tsql", "athena": "presto", "ansi": "", "generic": ""}

_T = exp.DataType.Type
_GENERIC_NAMES = [   # names, not members: sqlglot versions differ in which types exist
    ("BIGINT UBIGINT BIGSERIAL", "BIGINTEGER"), ("SMALLINT USMALLINT TINYINT UTINYINT SMALLSERIAL", "SMALLINTEGER"),
    ("INT UINT MEDIUMINT UMEDIUMINT SERIAL", "INTEGER"), ("DECIMAL BIGDECIMAL MONEY SMALLMONEY UDECIMAL", "NUMERIC"),
    ("FLOAT DOUBLE", "FLOAT"), ("BOOLEAN BIT", "BOOLEAN"), ("DATE DATE32", "DATE"),
    ("DATETIME DATETIME64 DATETIME2 TIMESTAMP TIMESTAMPTZ TIMESTAMPLTZ TIMESTAMPNTZ SMALLDATETIME", "DATETIME"),
    ("TIME TIMETZ", "TIME"), ("CHAR NCHAR VARCHAR NVARCHAR", "STRING"), ("TEXT MEDIUMTEXT LONGTEXT TINYTEXT", "TEXT"),
    ("JSON JSONB VARIANT OBJECT", "JSON"), ("UUID UNIQUEIDENTIFIER", "UUID"),
    ("BINARY VARBINARY BLOB MEDIUMBLOB LONGBLOB TINYBLOB IMAGE", "LARGEBINARY"), ("ARRAY", "ARRAY"), ("ENUM", "ENUM"),
]
_GENERIC = [({getattr(_T, n) for n in names.split() if hasattr(_T, n)}, g) for names, g in _GENERIC_NAMES]


def _generic(kind: exp.DataType | None) -> str | None:
    if not isinstance(kind, exp.DataType):
        return None
    return next((g for types, g in _GENERIC if kind.this in types), None)


def normalize_dialect(dialect: str | None) -> str | None:
    if not dialect:
        return None
    d = dialect.strip().lower()
    d = DIALECT_ALIASES.get(d, d)
    return d or None


def _name(node) -> str:
    return node.name if isinstance(node, (exp.Identifier, exp.Column, exp.Table)) else str(node.this if hasattr(node, "this") else node)


def _table_ref(node: exp.Table) -> tuple[str | None, str]:
    parts = [p.name for p in node.parts] if hasattr(node, "parts") else [node.name]
    return (".".join(parts[:-1]) or None, parts[-1])


def _string(node) -> str | None:
    if node is None:
        return None
    if isinstance(node, exp.Literal):
        return node.this
    return node.sql() if hasattr(node, "sql") else str(node)


def _split_statements(text: str) -> list[str]:
    """Fallback splitter for files sqlglot can't read in one go: semicolons outside quotes and comments."""
    out, buf, quote, i = [], [], None, 0
    while i < len(text):
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = len(text) if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = len(text) if j < 0 else j + 2
            continue
        elif ch in "'\"`":
            quote = ch
            buf.append(ch)
        elif ch == ";":
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    out.append("".join(buf))
    return [s for s in (x.strip() for x in out) if s]


class _Builder:
    def __init__(self, dialect: str | None):
        self.dialect = dialect
        self.namespaces: dict[str | None, Namespace] = {}
        self.warnings: list[str] = []
        self.skipped: dict[str, int] = {}

    def ns(self, name: str | None) -> Namespace:
        if name not in self.namespaces:
            self.namespaces[name] = Namespace(name=name)
        return self.namespaces[name]

    def table(self, schema: str | None, name: str) -> Table | None:
        ns = self.namespaces.get(schema)
        hit = next((t for t in ns.tables if t.name.lower() == name.lower()), None) if ns else None
        if hit is None and schema is None:          # unqualified reference: search every schema
            hit = next((t for n in self.namespaces.values() for t in n.tables if t.name.lower() == name.lower()), None)
        return hit

    # ---------------------------------------------------------------- statements
    def add(self, st: exp.Expression) -> None:
        if isinstance(st, exp.Create):
            kind = (st.args.get("kind") or "").upper()
            if kind == "TABLE":
                self.create_table(st)
            elif kind in ("VIEW", "MATERIALIZED VIEW"):
                self.create_view(st)
            elif kind == "INDEX":
                self.create_index(st)
            elif kind in ("SCHEMA", "DATABASE"):
                self.ns(st.this.name if st.this else None)
            else:
                self.skip(f"CREATE {kind or '?'}")
        elif isinstance(st, exp.Comment):
            self.comment(st)
        elif isinstance(st, exp.Alter):
            self.alter(st)
        elif isinstance(st, exp.Command):
            self.skip(str(st.this).upper())
        else:
            self.skip(type(st).__name__.upper())

    def skip(self, what: str) -> None:
        self.skipped[what] = self.skipped.get(what, 0) + 1

    def create_table(self, st: exp.Create) -> None:
        target = st.this
        if not isinstance(target, exp.Schema):        # CREATE TABLE x AS SELECT / LIKE: no column list
            if isinstance(target, exp.Table):
                schema, name = _table_ref(target)
                self.warnings.append(f"{name}: CREATE TABLE without a column list (AS SELECT / LIKE) skipped")
            return
        schema, name = _table_ref(target.this)
        table = Table(name=name)
        for prop in (st.args.get("properties").expressions if st.args.get("properties") else []):
            if isinstance(prop, exp.SchemaCommentProperty):
                table.comment = _string(prop.this)
        pending_fk: list[ForeignKey] = []
        for item in target.expressions:
            if isinstance(item, exp.ColumnDef):
                self.column(table, item, pending_fk)
            else:
                self.table_constraint(table, item, pending_fk)
        table.foreign_keys.extend(pending_fk)
        ns = self.ns(schema)
        ns.tables = [t for t in ns.tables if t.name.lower() != name.lower()] + [table]

    def column(self, table: Table, cd: exp.ColumnDef, pending_fk: list[ForeignKey]) -> None:
        kind = cd.args.get("kind")
        col = Column(name=cd.name, ordinal=len(table.columns) + 1,
                     data_type=kind.sql(dialect=self.dialect) if kind is not None else "UNKNOWN",
                     generic_type=_generic(kind))
        for c in cd.args.get("constraints") or []:
            k = c.args.get("kind") if isinstance(c, exp.ColumnConstraint) else c
            if isinstance(k, exp.NotNullColumnConstraint):
                col.nullable = bool(k.args.get("allow_null"))
            elif isinstance(k, exp.PrimaryKeyColumnConstraint):
                if col.name not in table.primary_key:
                    table.primary_key.append(col.name)
                col.nullable = False
            elif isinstance(k, exp.UniqueColumnConstraint):
                table.unique_constraints.append(UniqueConstraint(columns=[col.name]))
            elif isinstance(k, exp.DefaultColumnConstraint):
                col.default = k.this.sql(dialect=self.dialect) if k.this is not None else None
            elif isinstance(k, (exp.AutoIncrementColumnConstraint, exp.GeneratedAsIdentityColumnConstraint)):
                col.autoincrement = True
            elif isinstance(k, exp.CommentColumnConstraint):
                col.comment = _string(k.this)
            elif isinstance(k, exp.CheckColumnConstraint):
                table.check_constraints.append(CheckConstraint(expression=k.this.sql(dialect=self.dialect)))
                check = k.this
                if isinstance(check, exp.In) and isinstance(check.this, exp.Column) and \
                        check.this.name.lower() == col.name.lower() and check.expressions and \
                        all(isinstance(v, exp.Literal) for v in check.expressions):
                    col.extras["allowed_values"] = [v.this for v in check.expressions]
            elif isinstance(k, (exp.Reference, exp.ForeignKey)):      # REFERENCES t(c) / FOREIGN KEY REFERENCES
                ref = k if isinstance(k, exp.Reference) else k.args.get("reference")
                fk = self._reference(ref, [col.name]) if ref is not None else None
                if fk:
                    fk.name = c.name if isinstance(c, exp.ColumnConstraint) and c.name else None
                    pending_fk.append(fk)
        if col.default is not None and col.default.upper() == "NULL":
            col.default = None
        if isinstance(kind, exp.DataType) and kind.this.name in ("SERIAL", "BIGSERIAL", "SMALLSERIAL"):
            col.autoincrement = True
        if col.name in table.primary_key:
            col.nullable = False
        table.columns.append(col)

    def _reference(self, ref: exp.Reference, columns: list[str]) -> ForeignKey | None:
        target = ref.this
        if isinstance(target, exp.Schema):
            schema, name = _table_ref(target.this)
            cols = [_name(c) for c in target.expressions]
        elif isinstance(target, exp.Table):
            schema, name = _table_ref(target)
            cols = []
        else:
            return None
        fk = ForeignKey(columns=columns, referred_schema=schema, referred_table=name, referred_columns=cols)
        for opt in ref.args.get("options") or []:
            text = str(opt).upper()
            if m := re.search(r"ON DELETE (CASCADE|SET NULL|SET DEFAULT|RESTRICT|NO ACTION)", text):
                fk.on_delete = m.group(1)
            if m := re.search(r"ON UPDATE (CASCADE|SET NULL|SET DEFAULT|RESTRICT|NO ACTION)", text):
                fk.on_update = m.group(1)
        return fk

    def table_constraint(self, table: Table, item, pending_fk: list[ForeignKey], name: str | None = None) -> None:
        if isinstance(item, exp.Constraint):
            # SQL Server: CONSTRAINT pk PRIMARY KEY CLUSTERED (cols) arrives as two parts
            clustered = [x for x in item.expressions
                         if type(x).__name__ in ("ClusteredColumnConstraint", "NonClusteredColumnConstraint")]
            cols = [_name(c.this if isinstance(c, exp.Ordered) else c)
                    for x in clustered for c in (x.this if isinstance(x.this, list) else [x.this])]
            for inner in item.expressions:
                if cols and isinstance(inner, exp.PrimaryKeyColumnConstraint):
                    table.primary_key, table.primary_key_name = cols, item.name
                    for col in table.columns:
                        if col.name in cols:
                            col.nullable = False
                elif cols and isinstance(inner, exp.UniqueColumnConstraint) and inner.this is None:
                    table.unique_constraints.append(UniqueConstraint(name=item.name, columns=cols))
                elif inner not in clustered:
                    self.table_constraint(table, inner, pending_fk, item.name)
            return
        if isinstance(item, exp.PrimaryKey):
            table.primary_key = [_name(c) for c in item.expressions]
            table.primary_key_name = name
            for col in table.columns:
                if col.name in table.primary_key:
                    col.nullable = False
        elif isinstance(item, exp.ForeignKey):
            ref = item.args.get("reference")
            fk = self._reference(ref, [_name(c) for c in item.expressions]) if ref is not None else None
            if fk:
                fk.name = name
                for key, attr in (("delete", "on_delete"), ("update", "on_update")):
                    if item.args.get(key):
                        setattr(fk, attr, str(item.args[key]).upper())
                pending_fk.append(fk)
        elif isinstance(item, exp.UniqueColumnConstraint):
            cols = item.this.expressions if isinstance(item.this, exp.Schema) else []
            table.unique_constraints.append(UniqueConstraint(name=name or (item.this.this.name if isinstance(
                item.this, exp.Schema) and isinstance(item.this.this, exp.Identifier) else None),
                columns=[_name(c) for c in cols]))
        elif isinstance(item, exp.IndexColumnConstraint):
            cols = [_name(c.this if isinstance(c, exp.Ordered) else c) for c in item.expressions]
            table.indexes.append(Index(name=item.name or None, columns=cols))
        elif isinstance(item, (exp.CheckColumnConstraint, exp.Check)):
            table.check_constraints.append(CheckConstraint(name=name, expression=item.this.sql(dialect=self.dialect)))
        elif isinstance(item, exp.ColumnConstraint):
            self.table_constraint(table, item.args.get("kind"), pending_fk, name or item.name or None)

    def create_view(self, st: exp.Create) -> None:
        target = st.this
        cols: list[str] = []
        if isinstance(target, exp.Schema):
            cols = [_name(c) for c in target.expressions]
            target = target.this
        schema, name = _table_ref(target)
        query = st.expression
        if not cols and isinstance(query, exp.Query):
            cols = [s.alias_or_name for s in query.selects if s.alias_or_name and s.alias_or_name != "*"]
        materialized = "MATERIALIZED" in (st.args.get("kind") or "").upper() or any(
            isinstance(p, exp.MaterializedProperty) for p in (st.args.get("properties").expressions
                                                              if st.args.get("properties") else []))
        view = View(name=name, materialized=materialized,
                    definition=query.sql(dialect=self.dialect, pretty=True) if query is not None else None,
                    columns=[Column(name=c, ordinal=i, data_type="UNKNOWN") for i, c in enumerate(cols, 1)])
        ns = self.ns(schema)
        ns.views = [v for v in ns.views if v.name.lower() != name.lower()] + [view]

    def create_index(self, st: exp.Create) -> None:
        idx = st.this
        tbl = idx.args.get("table") if isinstance(idx, exp.Index) else None
        if tbl is None:
            return self.skip("CREATE INDEX")
        table = self.table(*_table_ref(tbl))
        if table is None:
            self.warnings.append(f"Index {idx.name}: table {tbl.sql()} not defined in the file")
            return
        params = idx.args.get("params")
        cols_src = params.args.get("columns") if params is not None else idx.args.get("columns")
        cols = [_name(c.this if isinstance(c, exp.Ordered) else c) for c in (cols_src or [])]
        table.indexes.append(Index(name=idx.name or None, columns=cols, unique=bool(st.args.get("unique"))))

    def comment(self, st: exp.Comment) -> None:
        kind = (st.args.get("kind") or "").upper()
        text = _string(st.args.get("expression"))
        target = st.this
        if kind == "TABLE" or kind == "VIEW":
            schema, name = _table_ref(target)
            t = self.table(schema, name)
            if t:
                t.comment = text
            else:
                v = next((v for n in self.namespaces.values() for v in n.views if v.name.lower() == name.lower()), None)
                if v:
                    v.comment = text
        elif kind == "COLUMN" and isinstance(target, exp.Column):
            parts = [p.name for p in target.parts]
            if len(parts) >= 2:
                t = self.table(".".join(parts[:-2]) or None, parts[-2])
                col = next((c for c in t.columns if c.name.lower() == parts[-1].lower()), None) if t else None
                if col:
                    col.comment = text

    def alter(self, st: exp.Alter) -> None:
        if st.this is None:
            return
        table = self.table(*_table_ref(st.this))
        if table is None:
            return self.skip("ALTER TABLE (table not in file)")
        pending: list[ForeignKey] = []
        for action in st.args.get("actions") or []:
            inner = action.this if isinstance(action, exp.AddConstraint) else action
            if isinstance(inner, exp.ColumnDef):
                self.column(table, inner, pending)
            elif isinstance(action, exp.AddConstraint):
                for c in action.expressions or [inner]:
                    self.table_constraint(table, c, pending)
            else:
                self.table_constraint(table, inner, pending)
        table.foreign_keys.extend(pending)


def parse_ddl(text: str, dialect: str | None = None) -> DatabaseSchema:
    dialect = normalize_dialect(dialect)
    if dialect and dialect not in DIALECTS and dialect not in sqlglot.dialects.DIALECTS and \
            dialect not in [d.lower() for d in sqlglot.dialects.DIALECTS]:
        raise ValueError(f"Unknown SQL dialect '{dialect}'. Try one of: {', '.join(DIALECTS)}")
    b = _Builder(dialect)
    logging.getLogger("sqlglot").setLevel(logging.ERROR)     # unsupported statements are reported in warnings
    try:
        statements = sqlglot.parse(text, read=dialect)
    except ParseError:
        statements = None
    if statements is None:                       # parse statement by statement, keeping what can be read
        statements = []
        for i, chunk in enumerate(_split_statements(text), 1):
            try:
                statements += sqlglot.parse(chunk, read=dialect)
            except ParseError as exc:
                first = chunk.splitlines()[0][:80]
                b.warnings.append(f"Statement {i} not understood ({first}…): {str(exc).splitlines()[0][:160]}")
    for st in statements:
        if st is not None:
            b.add(st)
    # default namespace: unqualified objects
    namespaces = [ns for ns in b.namespaces.values() if ns.tables or ns.views]
    if not namespaces:
        raise ValueError("No CREATE TABLE or CREATE VIEW statements found"
                         + (f" (dialect: {dialect})" if dialect else "; try choosing the SQL dialect"))
    for ns in namespaces:
        ns.tables.sort(key=lambda t: t.name.lower())
        ns.views.sort(key=lambda v: v.name.lower())
    if b.skipped:
        b.warnings.append("Skipped statements: " + ", ".join(f"{k} ×{v}" for k, v in sorted(b.skipped.items())))
    unresolved = [f"{t.name} → {fk.referred_table}" for ns in namespaces for t in ns.tables for fk in t.foreign_keys
                  if b.table(fk.referred_schema, fk.referred_table) is None]
    if unresolved:
        b.warnings.append("Foreign keys to tables not in the file: " + ", ".join(unresolved[:10])
                          + (f" (+{len(unresolved) - 10} more)" if len(unresolved) > 10 else ""))
    return DatabaseSchema(source_type=SourceType.FILE, namespaces=namespaces,
                          warnings=b.warnings)
