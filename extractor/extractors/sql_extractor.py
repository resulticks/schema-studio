"""Relational extractor built on SQLAlchemy reflection.

Works with any SQLAlchemy dialect. Uses the bulk ``get_multi_*`` inspector API
(SQLAlchemy 2.x) so large catalogs are read in a handful of queries, and falls
back to per-table calls for dialects that don't support it.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL, Dialect
from sqlalchemy.engine.reflection import Inspector
from sqlalchemy.exc import NoSuchModuleError, SQLAlchemyError

try:  # SQLAlchemy >= 2.0
    from sqlalchemy.engine.reflection import ObjectKind
except ImportError:  # pragma: no cover
    ObjectKind = None  # type: ignore

from ..config import get_settings
from ..models import (
    CheckConstraint, Column, DatabaseSchema, DiscoveredNamespace, DiscoveredObject, DiscoveryResult,
    ForeignKey, Index, Namespace, SourceType,
    Table, UniqueConstraint, View,
)
from .base import BaseExtractor, DriverNotInstalledError, ExtractionError, FileAccessError, check_db_file

log = logging.getLogger(__name__)

DRIVERNAMES: dict[SourceType, str] = {
    SourceType.POSTGRESQL: "postgresql+psycopg",
    SourceType.MYSQL: "mysql+pymysql",
    SourceType.MARIADB: "mariadb+pymysql",
    SourceType.MSSQL: "mssql+pymssql",
    SourceType.ORACLE: "oracle+oracledb",
    SourceType.SQLITE: "sqlite",
    SourceType.SNOWFLAKE: "snowflake",
    SourceType.CLICKHOUSE: "clickhousedb",
}

# pip package to suggest when the driver import fails
DRIVER_PACKAGES: dict[SourceType, str] = {
    SourceType.POSTGRESQL: "psycopg[binary]",
    SourceType.MYSQL: "pymysql",
    SourceType.MARIADB: "pymysql",
    SourceType.MSSQL: "pymssql",
    SourceType.ORACLE: "oracledb",
    SourceType.SQLITE: "(built in)",
    SourceType.SNOWFLAKE: "snowflake-sqlalchemy",
    SourceType.CLICKHOUSE: "clickhouse-connect",
}

DEFAULT_PORTS: dict[SourceType, int] = {
    SourceType.POSTGRESQL: 5432,
    SourceType.MYSQL: 3306,
    SourceType.MARIADB: 3306,
    SourceType.MSSQL: 1433,
    SourceType.ORACLE: 1521,
    SourceType.CLICKHOUSE: 8123,
}

SYSTEM_SCHEMAS: dict[SourceType, set[str]] = {
    SourceType.POSTGRESQL: {"information_schema", "pg_catalog", "pg_toast"},
    SourceType.MYSQL: {"information_schema", "mysql", "performance_schema", "sys"},
    SourceType.MARIADB: {"information_schema", "mysql", "performance_schema", "sys"},
    SourceType.MSSQL: {
        "information_schema", "sys", "guest", "db_owner", "db_accessadmin", "db_securityadmin",
        "db_ddladmin", "db_backupoperator", "db_datareader", "db_datawriter",
        "db_denydatareader", "db_denydatawriter",
    },
    SourceType.ORACLE: {
        "sys", "system", "outln", "dbsnmp", "appqossys", "audsys", "ctxsys", "dvsys", "dvf",
        "gsmadmin_internal", "lbacsys", "mdsys", "ojvmsys", "olapsys", "orddata", "ordplugins",
        "ordsys", "si_informtn_schema", "wmsys", "xdb", "anonymous", "gsmcatuser", "gsmuser",
        "remote_scheduler_agent", "sysbackup", "sysdg", "syskm", "sysrac", "xs$null", "dip",
        "mddata", "oracle_ocm", "ggsys", "gsmrootuser", "dgpdb_int", "pdbadmin",
    },
    SourceType.SNOWFLAKE: {"information_schema"},
    SourceType.CLICKHOUSE: {"system", "information_schema"},
}

# dialects where COMMENT ON is valid in generated DDL
COMMENT_ON_DIALECTS = {SourceType.POSTGRESQL, SourceType.ORACLE, SourceType.SNOWFLAKE, SourceType.DUCKDB}


def _snowflake_private_key(path: str | None, passphrase: str | None) -> bytes:
    """PEM private key (optionally encrypted) -> DER bytes, as the Snowflake connector expects."""
    if not path:
        raise ExtractionError("Snowflake key-pair login needs 'private_key_path'")
    try:
        from cryptography.hazmat.primitives import serialization
    except ImportError as exc:
        raise DriverNotInstalledError("snowflake (key-pair)", "cryptography") from exc
    try:
        pem = Path(path).expanduser().read_bytes()
    except OSError as exc:
        raise ExtractionError(f"Can't read private key: {exc.strerror}") from exc
    try:
        key = serialization.load_pem_private_key(pem, password=passphrase.encode() if passphrase else None)
    except (ValueError, TypeError) as exc:
        raise ExtractionError(f"Can't load private key ({exc}); check the passphrase") from exc
    return key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


class SqlAlchemyExtractor(BaseExtractor):
    def __init__(self, connection, options):
        super().__init__(connection, options)
        self.system_namespaces = SYSTEM_SCHEMAS.get(connection.source_type, set())

    # ------------------------------------------------------------------ connection

    def build_url(self) -> URL | str:
        c = self.connection
        st = c.source_type
        if c.url is not None:
            if st == SourceType.SQLITE and get_settings().file_db_root:
                raise FileAccessError("Use 'database' (file path) instead of 'url' when file_db_root is enforced")
            return c.url.get_secret_value()

        driver = DRIVERNAMES[st]
        if st == SourceType.SQLITE:
            path = check_db_file(c.database)  # type: ignore[arg-type]
            # read-only URI mode: never creates or modifies the file
            return URL.create(driver, database=f"file:{path}", query={"mode": "ro", "uri": "true"})
        if st == SourceType.SNOWFLAKE:
            method = c.auth_method or "password"
            query = dict(c.options)
            if method == "externalbrowser":
                query["authenticator"] = "externalbrowser"       # SSO: opens a browser on the server machine
            # key-pair and OAuth credentials go in connect_args, never in the URL
            password = c.resolve_password() if method == "password" else None
            return URL.create(driver, username=c.username, password=password, host=c.account,
                              database=c.database, query=query)
        return URL.create(driver, username=c.username, password=c.resolve_password(), host=c.host,
                          port=c.port or DEFAULT_PORTS.get(st), database=c.database, query=c.options)

    def _connect_args(self) -> dict[str, Any]:
        c = self.connection
        if c.source_type != SourceType.SNOWFLAKE or c.url is not None:
            return {}
        method = c.auth_method or "password"
        if method == "keypair":
            return {"private_key": _snowflake_private_key(c.private_key_path, c.resolve_password())}
        if method == "oauth":
            token = c.resolve_secret("token")
            if not token:
                raise ExtractionError("Snowflake OAuth login needs a token")
            return {"authenticator": "oauth", "token": token}
        return {}

    # ------------------------------------------------------------------ helpers

    def _safe(self, fn: Callable[[], Any], default: Any, what: str) -> Any:
        try:
            return fn()
        except NotImplementedError:
            return default
        except Exception as exc:  # noqa: BLE001 - one bad object must not sink the whole run
            self.warn(f"Could not read {what}: {exc.__class__.__name__}: {str(exc).splitlines()[0][:300]}")
            return default

    def _bulk(self, insp: Inspector, method: str, ns: str | None, names: list[str],
              kind: Any, default: Callable[[], Any]) -> dict[str, Any]:
        """Call get_multi_<method>; fall back to per-object get_<method>."""
        if not names:
            return {}
        multi = getattr(insp, f"get_multi_{method}", None)
        if multi is not None and kind is not None:
            try:
                result = multi(schema=ns, filter_names=names, kind=kind)
                return {key[1]: value for key, value in result.items()}
            except NotImplementedError:
                pass
            except Exception as exc:  # noqa: BLE001
                log.debug("get_multi_%s failed on %s, falling back: %s", method, ns, exc)
        single = getattr(insp, f"get_{method}")
        return {
            n: self._safe(lambda n=n: single(n, schema=ns), default(), f"{method} of {ns}.{n}")
            for n in names
        }

    @staticmethod
    def _column(ordinal: int, c: dict[str, Any], dialect: Dialect) -> Column:
        col_type = c["type"]
        if type(col_type).__name__ == "NullType":
            native = "UNKNOWN"
        else:
            try:
                native = col_type.compile(dialect=dialect)
            except Exception:  # noqa: BLE001
                native = repr(col_type)
        try:
            generic = type(col_type.as_generic()).__name__.upper()
        except Exception:  # noqa: BLE001
            generic = None
        extras: dict[str, Any] = {}
        if c.get("computed"):
            extras["computed"] = {"sqltext": str(c["computed"].get("sqltext")),
                                  "persisted": c["computed"].get("persisted")}
        if c.get("identity"):
            extras["identity"] = {k: v for k, v in c["identity"].items()
                                  if isinstance(v, (int, bool, str)) or v is None}
        auto = c.get("autoincrement")
        default = c.get("default")
        return Column(
            name=c["name"], ordinal=ordinal, data_type=native, generic_type=generic,
            nullable=bool(c.get("nullable", True)),
            default=None if default is None else str(default),
            autoincrement=auto if isinstance(auto, bool) else None,
            comment=c.get("comment"), extras=extras,
        )

    # ------------------------------------------------------------------ extraction

    def _connect(self):
        st = self.connection.source_type
        try:
            engine = create_engine(self.build_url(), pool_pre_ping=True, connect_args=self._connect_args())
        except (NoSuchModuleError, ModuleNotFoundError, ImportError) as exc:
            raise DriverNotInstalledError(st.value, DRIVER_PACKAGES.get(st, "the dialect package")) from exc
        try:
            with engine.connect():
                pass
            return engine, inspect(engine)
        except (ModuleNotFoundError, ImportError) as exc:
            engine.dispose()
            raise DriverNotInstalledError(st.value, DRIVER_PACKAGES.get(st, "the dialect package")) from exc
        except SQLAlchemyError as exc:
            engine.dispose()
            raise ExtractionError(f"Could not connect to {st.value}: {exc.__class__.__name__}: "
                                  f"{str(getattr(exc, 'orig', exc)).splitlines()[0][:300]}") from exc

    def discover(self) -> DiscoveryResult:
        engine, insp = self._connect()
        try:
            default_ns = self._safe(lambda: insp.default_schema_name, None, "default schema")
            all_ns = self._safe(insp.get_schema_names, [default_ns], "schema names") or [default_ns]
            out = []
            for ns in all_ns:
                if ns is not None and not self.options.include_system_schemas \
                        and ns.lower() in self.system_namespaces:
                    continue
                objs = [DiscoveredObject(name=t, kind="table")
                        for t in sorted(self._safe(lambda: insp.get_table_names(schema=ns), [], f"tables in {ns}"))]
                objs += [DiscoveredObject(name=v, kind="view")
                         for v in sorted(self._safe(lambda: insp.get_view_names(schema=ns), [], f"views in {ns}"))]
                mv = getattr(insp, "get_materialized_view_names", None)
                if mv is not None:
                    objs += [DiscoveredObject(name=v, kind="materialized_view")
                             for v in sorted(self._safe(lambda: mv(schema=ns), [], f"materialized views in {ns}"))]
                out.append(DiscoveredNamespace(name=ns, objects=objs))
            version = engine.dialect.server_version_info
            return DiscoveryResult(source_type=self.connection.source_type, database=self._db_label(engine),
                                   server_version=".".join(map(str, version)) if version else None,
                                   namespaces=out, warnings=self.warnings)
        finally:
            engine.dispose()

    def _db_label(self, engine) -> str | None:
        database = engine.url.database
        if self.connection.source_type == SourceType.SQLITE and database:
            database = Path(database.removeprefix("file:")).name
        return database

    def extract(self) -> DatabaseSchema:
        st = self.connection.source_type
        engine, insp = self._connect()
        try:

            default_ns = self._safe(lambda: insp.default_schema_name, None, "default schema")
            all_ns = self._safe(insp.get_schema_names, [default_ns], "schema names") or [default_ns]
            namespaces = [self._extract_namespace(insp, engine.dialect, ns)
                          for ns in all_ns if self.namespace_allowed(ns)]

            version = engine.dialect.server_version_info
            database = self._db_label(engine)
            return DatabaseSchema(
                source_type=st,
                database=database,
                server_version=".".join(str(p) for p in version) if version else None,
                default_namespace=default_ns,
                namespaces=namespaces,
                warnings=self.warnings,
            )
        finally:
            engine.dispose()

    def _extract_namespace(self, insp: Inspector, dialect: Dialect, ns: str | None) -> Namespace:
        log.info("Reflecting schema %s", ns)
        tbl_kind = ObjectKind.TABLE if ObjectKind else None
        names = [t for t in sorted(self._safe(lambda: insp.get_table_names(schema=ns), [], f"tables in {ns}"))
                 if self.table_allowed(t, ns)]

        columns = self._bulk(insp, "columns", ns, names, tbl_kind, list)
        pks = self._bulk(insp, "pk_constraint", ns, names, tbl_kind, dict)
        fks = self._bulk(insp, "foreign_keys", ns, names, tbl_kind, list)
        idxs = self._bulk(insp, "indexes", ns, names, tbl_kind, list)
        uqs = self._bulk(insp, "unique_constraints", ns, names, tbl_kind, list)
        cks = self._bulk(insp, "check_constraints", ns, names, tbl_kind, list)
        comments = self._bulk(insp, "table_comment", ns, names, tbl_kind, dict)

        if self.connection.source_type == SourceType.SQLITE:
            self._sqlite_fk_actions(insp, ns, fks)

        tables = []
        for name in names:
            pk = pks.get(name) or {}
            tables.append(Table(
                name=name,
                comment=(comments.get(name) or {}).get("text"),
                columns=[self._column(i, c, dialect) for i, c in enumerate(columns.get(name) or [], 1)],
                primary_key=pk.get("constrained_columns") or [],
                primary_key_name=pk.get("name"),
                foreign_keys=[
                    ForeignKey(
                        name=fk.get("name"), columns=fk["constrained_columns"],
                        referred_schema=fk.get("referred_schema"), referred_table=fk["referred_table"],
                        referred_columns=fk["referred_columns"],
                        on_delete=(fk.get("options") or {}).get("ondelete"),
                        on_update=(fk.get("options") or {}).get("onupdate"),
                    ) for fk in fks.get(name) or []
                ],
                indexes=[self._index(ix) for ix in idxs.get(name) or []],
                unique_constraints=[UniqueConstraint(name=u.get("name"), columns=u["column_names"])
                                    for u in uqs.get(name) or []],
                check_constraints=[CheckConstraint(name=ck.get("name"), expression=str(ck["sqltext"]))
                                   for ck in cks.get(name) or []],
            ))

        views: list[View] = []
        if self.options.include_views:
            views += self._extract_views(insp, dialect, ns, materialized=False)
            views += self._extract_views(insp, dialect, ns, materialized=True)
        return Namespace(name=ns, tables=tables, views=views)

    def _sqlite_fk_actions(self, insp: Inspector, ns: str | None, fks: dict[str, list]) -> None:
        """SQLAlchemy misses ON DELETE/UPDATE on inline REFERENCES; PRAGMA has them."""
        from sqlalchemy import text
        prefix = f'"{ns}".' if ns else ""
        with insp.bind.connect() as conn:
            for table, items in fks.items():
                if not items:
                    continue
                rows = conn.execute(text(f"PRAGMA {prefix}foreign_key_list(\"{table}\")")).mappings().all()
                by_id: dict[int, dict] = {}
                for r in rows:
                    g = by_id.setdefault(r["id"], {"table": r["table"], "from": [], "del": r["on_delete"], "upd": r["on_update"]})
                    g["from"].append(r["from"])
                for fk in items:
                    opts = fk.setdefault("options", {})
                    for g in by_id.values():
                        if g["table"] == fk["referred_table"] and g["from"] == fk["constrained_columns"]:
                            if g["del"] and g["del"] != "NO ACTION":
                                opts.setdefault("ondelete", g["del"])
                            if g["upd"] and g["upd"] != "NO ACTION":
                                opts.setdefault("onupdate", g["upd"])

    @staticmethod
    def _index(ix: dict[str, Any]) -> Index:
        cols = [c for c in ix.get("column_names") or [] if c is not None]
        if ix.get("expressions"):
            cols = [str(e) for e in ix["expressions"]]
        extras = {}
        if ix.get("duplicates_constraint"):
            extras["duplicates_constraint"] = ix["duplicates_constraint"]
        if ix.get("dialect_options"):
            extras["dialect_options"] = {k: str(v) for k, v in ix["dialect_options"].items()}
        return Index(name=ix.get("name"), columns=cols, unique=bool(ix.get("unique")), extras=extras)

    def _extract_views(self, insp: Inspector, dialect: Dialect, ns: str | None, materialized: bool) -> list[View]:
        if materialized:
            lister = getattr(insp, "get_materialized_view_names", None)
            if lister is None:
                return []
            kind = ObjectKind.MATERIALIZED_VIEW if ObjectKind else None
        else:
            lister = insp.get_view_names
            kind = ObjectKind.VIEW if ObjectKind else None
        label = "materialized views" if materialized else "views"
        names = [v for v in sorted(self._safe(lambda: lister(schema=ns), [], f"{label} in {ns}"))
                 if self.table_allowed(v, ns)]
        columns = self._bulk(insp, "columns", ns, names, kind, list)
        views = []
        for name in names:
            definition = None
            if self.options.include_view_definitions:
                definition = self._safe(lambda: insp.get_view_definition(name, schema=ns), None,
                                        f"definition of {ns}.{name}")
            comment = self._safe(lambda: (insp.get_table_comment(name, schema=ns) or {}).get("text"), None,
                                 f"comment of {ns}.{name}")
            views.append(View(
                name=name, materialized=materialized, definition=definition, comment=comment,
                columns=[self._column(i, c, dialect) for i, c in enumerate(columns.get(name) or [], 1)],
            ))
        return views
