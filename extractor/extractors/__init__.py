"""Extractor registry. Add a new source by mapping it to an extractor class."""
from importlib.util import find_spec

from ..models import ConnectionConfig, ExtractOptions, SourceType
from .base import BaseExtractor, DriverNotInstalledError, ExtractionError, FileAccessError
from .duckdb_extractor import DuckDBExtractor
from .file_extractor import FileExtractor
from .mongo_extractor import MongoExtractor
from .saas.hubspot import HubSpotExtractor
from .saas.salesforce import SalesforceExtractor
from .sql_extractor import DRIVER_PACKAGES, SqlAlchemyExtractor

EXTRACTORS: dict[SourceType, type[BaseExtractor]] = {
    **{st: SqlAlchemyExtractor for st in SourceType},
    SourceType.DUCKDB: DuckDBExtractor,
    SourceType.MONGODB: MongoExtractor,
    SourceType.SALESFORCE: SalesforceExtractor,
    SourceType.HUBSPOT: HubSpotExtractor,
    SourceType.FILE: FileExtractor,
}

# importable module that proves the driver is present
_DRIVER_MODULES: dict[SourceType, str] = {
    SourceType.POSTGRESQL: "psycopg",
    SourceType.MYSQL: "pymysql",
    SourceType.MARIADB: "pymysql",
    SourceType.MSSQL: "pymssql",
    SourceType.ORACLE: "oracledb",
    SourceType.SQLITE: "sqlite3",
    SourceType.DUCKDB: "duckdb",
    SourceType.SNOWFLAKE: "snowflake.sqlalchemy",
    SourceType.CLICKHOUSE: "clickhouse_connect",
    SourceType.MONGODB: "pymongo",
    SourceType.SALESFORCE: "httpx",
    SourceType.HUBSPOT: "httpx",
    SourceType.FILE: "sqlglot",
}


def driver_available(source: SourceType) -> bool:
    try:
        return find_spec(_DRIVER_MODULES[source]) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def driver_package(source: SourceType) -> str:
    return {SourceType.MONGODB: "pymongo", SourceType.DUCKDB: "duckdb", SourceType.SALESFORCE: "httpx",
            SourceType.HUBSPOT: "httpx", SourceType.FILE: "sqlglot"}.get(source) or DRIVER_PACKAGES[source]


def get_extractor(connection: ConnectionConfig, options: ExtractOptions) -> BaseExtractor:
    # Only enforce the pre-check for the default driver; a custom url may use another one.
    if connection.url is None and not driver_available(connection.source_type):
        raise DriverNotInstalledError(connection.source_type.value, driver_package(connection.source_type))
    return EXTRACTORS[connection.source_type](connection, options)


__all__ = [
    "BaseExtractor", "DriverNotInstalledError", "ExtractionError", "FileAccessError",
    "driver_available", "driver_package", "get_extractor",
]
