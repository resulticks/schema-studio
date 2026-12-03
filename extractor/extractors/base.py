"""Base extractor contract, shared filtering and errors."""
from __future__ import annotations

import fnmatch
from abc import ABC, abstractmethod
from pathlib import Path

from ..models import ConnectionConfig, DatabaseSchema, DiscoveryResult, ExtractOptions


class ExtractionError(Exception):
    """Connection or extraction failure on the source side."""


class DriverNotInstalledError(ExtractionError):
    def __init__(self, source: str, package: str):
        super().__init__(f"Driver for '{source}' is not installed. Install it with: pip install {package}")
        self.package = package


class FileAccessError(ExtractionError):
    """A file-based database path is outside the allowed root or missing."""


def check_db_file(raw: str) -> Path:
    """Validate a sqlite/duckdb path: must exist and sit under file_db_root when configured."""
    from ..config import get_settings
    path = Path(raw).expanduser().resolve()
    root = get_settings().file_db_root
    if root and not path.is_relative_to(Path(root).expanduser().resolve()):
        raise FileAccessError(f"Database file must be under the configured root '{root}'")
    if not path.is_file():
        raise FileAccessError(f"Database file not found: {raw}")
    return path


def _matches(name: str, patterns: list[str]) -> bool:
    lname = name.lower()
    return any(fnmatch.fnmatchcase(lname, p.lower()) for p in patterns)


class BaseExtractor(ABC):
    #: lower-cased names of schemas/databases skipped unless explicitly requested
    system_namespaces: set[str] = set()

    def __init__(self, connection: ConnectionConfig, options: ExtractOptions):
        self.connection = connection
        self.options = options
        self.warnings: list[str] = []

    @abstractmethod
    def extract(self) -> DatabaseSchema:
        ...

    @abstractmethod
    def discover(self) -> DiscoveryResult:
        """List namespaces and their tables/views without reading columns (fast; for selection UIs)."""

    # ------------------------------------------------------------------ exact selection
    def _selection(self) -> tuple[set[tuple[str, str]], set[str]]:
        """options.tables -> ({(schema, table)}, {bare table}) all lower-cased."""
        qualified, bare = set(), set()
        for entry in self.options.tables or []:
            entry = entry.strip()
            if not entry:
                continue
            ns, sep, name = entry.rpartition(".")
            if sep and ns:
                qualified.add((ns.lower(), name.lower()))
            else:
                bare.add(name.lower())
        return qualified, bare

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def namespace_allowed(self, name: str | None) -> bool:
        if name is None:
            return True
        if self.options.tables is not None:
            qualified, bare = self._selection()
            if any(ns == name.lower() for ns, _ in qualified):
                return True          # explicitly selected, even a system schema
            if not bare:
                return False
        # Some engines report "catalog.schema" (e.g. DuckDB); filters match either form.
        candidates = {name, name.rsplit(".", 1)[-1]}
        if self.options.include_schemas:
            allowed = any(_matches(c, self.options.include_schemas) for c in candidates)
        else:
            is_system = any(c.lower() in self.system_namespaces for c in candidates | {name.split(".", 1)[0]})
            allowed = self.options.include_system_schemas or not is_system
        return allowed and not any(_matches(c, self.options.exclude_schemas) for c in candidates)

    def table_allowed(self, name: str, namespace: str | None = None) -> bool:
        if self.options.tables is not None:
            qualified, bare = self._selection()
            lname = name.lower()
            if lname not in bare and (namespace is None or ((namespace.lower(), lname) not in qualified)):
                return False
        if self.options.include_tables and not _matches(name, self.options.include_tables):
            return False
        return not _matches(name, self.options.exclude_tables)
