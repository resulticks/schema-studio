"""A schema file as a source. connection.database is the file's path; connection.options may hold
format (auto | sql | json_schema | schema_json | dbml | markdown | csv) and dialect (for SQL DDL)."""
from __future__ import annotations

from pathlib import Path

from ..importers import MAX_FILE_BYTES, parse_schema_file
from ..models import DatabaseSchema, DiscoveredNamespace, DiscoveredObject, DiscoveryResult, SourceType
from .base import BaseExtractor, ExtractionError, FileAccessError, check_db_file


def uploads_root() -> Path:
    from ..config import get_settings
    return Path(get_settings().data_dir).expanduser().resolve()


class FileExtractor(BaseExtractor):
    def _path(self) -> Path:
        raw = self.connection.database
        if not raw:
            raise FileAccessError("No schema file: upload one, or give its path")
        path = Path(raw).expanduser().resolve()
        if path.is_relative_to(uploads_root()):        # uploaded through the editor
            if not path.is_file():
                raise FileAccessError("The uploaded file is missing; upload it again")
            return path
        return check_db_file(raw)                      # a path on the server: same rules as SQLite / DuckDB files

    def _read(self) -> DatabaseSchema:
        path = self._path()
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ExtractionError(f"{path.name} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        opts = self.connection.options or {}
        try:
            return parse_schema_file(text, path.name, opts.get("format", "auto"), opts.get("dialect"))
        except ValueError as exc:
            raise ExtractionError(f"{path.name}: {exc}") from exc

    def extract(self) -> DatabaseSchema:
        schema = self._read()
        for ns in schema.namespaces:
            if not self.namespace_allowed(ns.name):
                ns.tables, ns.views = [], []
                continue
            ns.tables = [t for t in ns.tables if self.table_allowed(t.name, ns.name)]
            ns.views = [v for v in ns.views if self.options.include_views and self.table_allowed(v.name, ns.name)]
            if not self.options.include_view_definitions:
                for v in ns.views:
                    v.definition = None
        schema.namespaces = [ns for ns in schema.namespaces if ns.tables or ns.views]
        schema.warnings = self.warnings + schema.warnings
        return schema

    def discover(self) -> DiscoveryResult:
        schema = self._read()
        return DiscoveryResult(
            source_type=SourceType.FILE, database=schema.database, server_version=schema.server_version,
            warnings=schema.warnings,
            namespaces=[DiscoveredNamespace(name=ns.name, objects=[
                *[DiscoveredObject(name=t.name, kind="table", label=t.business_name) for t in ns.tables],
                *[DiscoveredObject(name=v.name, kind="materialized_view" if v.materialized else "view",
                                   label=v.business_name) for v in ns.views]])
                for ns in schema.namespaces])
