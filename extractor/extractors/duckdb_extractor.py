"""DuckDB extractor using DuckDB's native catalog functions.

Reads duckdb_tables/columns/constraints/indexes/views directly instead of going
through duckdb-engine, whose reflection relies on Postgres catalog features that
DuckDB doesn't implement. Opens the file read-only.
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any

from ..models import (
    CheckConstraint, Column, DatabaseSchema, DiscoveredNamespace, DiscoveredObject, DiscoveryResult,
    ForeignKey, Index, Namespace, SourceType,
    Table, UniqueConstraint, View,
)
from .base import BaseExtractor, DriverNotInstalledError, ExtractionError, check_db_file

log = logging.getLogger(__name__)

_REF_SCHEMA = re.compile(r'REFERENCES\s+(?:"?([^".\s(]+)"?\.)?"?[^"(\s]+"?\s*\(', re.I)
_REF_FULL = re.compile(r'REFERENCES\s+(?:"?[^".\s(]+"?\.)?"?([^"(\s]+)"?\s*\(([^)]*)\)', re.I)
_FK_COLS = re.compile(r'FOREIGN\s+KEY\s*\(([^)]*)\)', re.I)


def _split_cols(text: str) -> list[str]:
    return [c.strip().strip('"') for c in text.split(",") if c.strip()]


class DuckDBExtractor(BaseExtractor):
    system_namespaces = {"information_schema", "pg_catalog"}

    def _path(self) -> str:
        c = self.connection
        if c.url is not None:
            raw = c.url.get_secret_value()
            raw = re.sub(r"^duckdb:///?", "", raw)
            return str(check_db_file(raw))
        return str(check_db_file(c.database))  # type: ignore[arg-type]

    @staticmethod
    def _rows(con, sql: str, params: list | None = None) -> list[dict[str, Any]]:
        cur = con.execute(sql, params or [])
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def _select(self, con, fn: str, wanted: list[str], tail: str, params: list) -> list[dict[str, Any]]:
        """SELECT the wanted columns from a catalog function, NULL-filling any this version lacks."""
        have = {d[0] for d in con.execute(f"SELECT * FROM {fn} LIMIT 0").description}
        missing = [c for c in wanted if c not in have]
        if missing:
            log.debug("%s lacks %s on this DuckDB version", fn, missing)
        cols = ", ".join(c if c in have else f"NULL AS {c}" for c in wanted)
        tail = tail if "constraint_index" in have else tail.replace("ORDER BY constraint_index", "")
        return self._rows(con, f"SELECT {cols} FROM {fn} {tail}", params)

    def _open(self):
        try:
            import duckdb
        except ImportError as exc:
            raise DriverNotInstalledError("duckdb", "duckdb") from exc
        try:
            return duckdb.connect(self._path(), read_only=True)
        except duckdb.Error as exc:
            raise ExtractionError(f"Could not open duckdb file: {exc}") from exc

    def discover(self) -> DiscoveryResult:
        con = self._open()
        try:
            db = con.execute("SELECT current_database()").fetchone()[0]
            version = con.execute("SELECT version()").fetchone()[0]
            tables = self._select(con, "duckdb_tables()", ["schema_name", "table_name", "estimated_size"],
                                  "WHERE database_name = ? AND NOT internal AND NOT temporary "
                                  "ORDER BY schema_name, table_name", [db])
            views = self._select(con, "duckdb_views()", ["schema_name", "view_name"],
                                 "WHERE database_name = ? AND NOT internal AND NOT temporary "
                                 "ORDER BY schema_name, view_name", [db])
        finally:
            con.close()
        spaces: dict[str, DiscoveredNamespace] = {}
        for r in tables:
            spaces.setdefault(r["schema_name"], DiscoveredNamespace(name=r["schema_name"])).objects.append(
                DiscoveredObject(name=r["table_name"], kind="table", estimated_rows=r["estimated_size"]))
        for r in views:
            spaces.setdefault(r["schema_name"], DiscoveredNamespace(name=r["schema_name"])).objects.append(
                DiscoveredObject(name=r["view_name"], kind="view"))
        out = [ns for name, ns in sorted(spaces.items())
               if self.options.include_system_schemas or name.lower() not in self.system_namespaces]
        return DiscoveryResult(source_type=SourceType.DUCKDB, database=db, server_version=version, namespaces=out)

    def extract(self) -> DatabaseSchema:
        try:
            import duckdb
        except ImportError as exc:
            raise DriverNotInstalledError("duckdb", "duckdb") from exc
        path = self._path()
        try:
            con = duckdb.connect(path, read_only=True)
        except duckdb.Error as exc:
            raise ExtractionError(f"Could not open duckdb file: {exc}") from exc
        try:
            db = con.execute("SELECT current_database()").fetchone()[0]
            version = con.execute("SELECT version()").fetchone()[0]
            p = [db]
            # Catalog columns differ across DuckDB versions; missing ones come back as NULL.
            tables = self._select(con, "duckdb_tables()",
                                  ["schema_name", "table_name", "comment", "estimated_size"],
                                  "WHERE database_name = ? AND NOT internal AND NOT temporary "
                                  "ORDER BY schema_name, table_name", p)
            views = self._select(con, "duckdb_views()", ["schema_name", "view_name", "comment", "sql"],
                                 "WHERE database_name = ? AND NOT internal AND NOT temporary "
                                 "ORDER BY schema_name, view_name", p)
            columns = self._select(con, "duckdb_columns()",
                                   ["schema_name", "table_name", "column_name", "column_index", "comment",
                                    "column_default", "is_nullable", "data_type", "is_generated",
                                    "generation_expression"],
                                   "WHERE database_name = ? AND NOT internal "
                                   "ORDER BY schema_name, table_name, column_index", p)
            constraints = self._select(con, "duckdb_constraints()",
                                       ["schema_name", "table_name", "constraint_type", "constraint_name",
                                        "constraint_column_names", "expression", "constraint_text",
                                        "referenced_table", "referenced_column_names", "constraint_index"],
                                       "WHERE database_name = ? ORDER BY constraint_index", p)
            indexes = self._select(con, "duckdb_indexes()",
                                   ["schema_name", "table_name", "index_name", "is_unique", "expressions", "sql"],
                                   "WHERE database_name = ?", p)
        finally:
            con.close()

        for r in columns:  # some old versions report is_nullable as 'YES'/'NO'
            if isinstance(r["is_nullable"], str):
                r["is_nullable"] = r["is_nullable"].upper() in ("YES", "TRUE", "1")

        cols_by: dict[tuple, list[Column]] = defaultdict(list)
        for r in columns:
            extras = {}
            if r.get("is_generated"):
                extras["computed"] = {"sqltext": r.get("generation_expression")}
            cols_by[(r["schema_name"], r["table_name"])].append(Column(
                name=r["column_name"], ordinal=r["column_index"], data_type=r["data_type"],
                generic_type=(r["data_type"] or "").split("(")[0].upper() or None, nullable=bool(r["is_nullable"]),
                default=r["column_default"], comment=r["comment"], extras=extras))

        cons_by: dict[tuple, list[dict]] = defaultdict(list)
        for r in constraints:
            cons_by[(r["schema_name"], r["table_name"])].append(r)
        idx_by: dict[tuple, list[dict]] = defaultdict(list)
        for r in indexes:
            idx_by[(r["schema_name"], r["table_name"])].append(r)

        namespaces: dict[str, Namespace] = {}

        def ns(name: str) -> Namespace | None:
            if not self.namespace_allowed(name):
                return None
            return namespaces.setdefault(name, Namespace(name=name))

        for t in tables:
            key = (t["schema_name"], t["table_name"])
            target = ns(t["schema_name"])
            if target is None or not self.table_allowed(t["table_name"], t["schema_name"]):
                continue
            table = Table(name=t["table_name"], comment=t["comment"], columns=cols_by.get(key, []),
                          extras={"estimated_rows": t["estimated_size"]})
            for c in cons_by.get(key, []):
                ctype, cols = c["constraint_type"], list(c["constraint_column_names"] or [])
                if ctype == "PRIMARY KEY":
                    table.primary_key, table.primary_key_name = cols, c["constraint_name"]
                elif ctype == "UNIQUE":
                    table.unique_constraints.append(UniqueConstraint(name=c["constraint_name"], columns=cols))
                elif ctype == "CHECK":
                    table.check_constraints.append(CheckConstraint(name=c["constraint_name"],
                                                                   expression=c["expression"] or ""))
                elif ctype == "FOREIGN KEY":
                    text = c["constraint_text"] or ""
                    m = _REF_SCHEMA.search(text)
                    full = _REF_FULL.search(text)
                    ref_table = c["referenced_table"] or (full.group(1) if full else None)
                    ref_cols = list(c["referenced_column_names"] or []) or (_split_cols(full.group(2)) if full else [])
                    if not cols and (fk_cols := _FK_COLS.search(text)):
                        cols = _split_cols(fk_cols.group(1))
                    if not ref_table:
                        self.warn(f"Could not parse foreign key on {t['schema_name']}.{t['table_name']}: {text}")
                        continue
                    table.foreign_keys.append(ForeignKey(
                        name=c["constraint_name"], columns=cols,
                        referred_schema=(m.group(1) if m and m.group(1) else t["schema_name"]),
                        referred_table=ref_table, referred_columns=ref_cols))
            for ix in idx_by.get(key, []):
                exprs = [str(e).strip('"') for e in (ix["expressions"] or [])]
                if isinstance(ix["expressions"], str):  # older DuckDB returns a string
                    exprs = [e.strip(' "') for e in ix["expressions"].strip("[]").split(",")]
                table.indexes.append(Index(name=ix["index_name"], columns=exprs, unique=bool(ix["is_unique"]),
                                           extras={"sql": ix["sql"]}))
            target.tables.append(table)

        if self.options.include_views:
            for v in views:
                target = ns(v["schema_name"])
                if target is None or not self.table_allowed(v["view_name"], v["schema_name"]):
                    continue
                target.views.append(View(
                    name=v["view_name"], comment=v["comment"], columns=cols_by.get((v["schema_name"], v["view_name"]), []),
                    definition=v["sql"] if self.options.include_view_definitions else None))

        return DatabaseSchema(
            source_type=SourceType.DUCKDB, database=db, server_version=version, default_namespace="main",
            namespaces=list(namespaces.values()), warnings=self.warnings,
        )
