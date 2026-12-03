"""Request models and the canonical, source-agnostic schema model."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, SecretStr, model_validator


class SourceType(str, Enum):
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"
    MARIADB = "mariadb"
    MSSQL = "mssql"
    ORACLE = "oracle"
    SQLITE = "sqlite"
    DUCKDB = "duckdb"
    SNOWFLAKE = "snowflake"
    CLICKHOUSE = "clickhouse"
    MONGODB = "mongodb"
    SALESFORCE = "salesforce"
    HUBSPOT = "hubspot"
    FILE = "file"            # an imported schema file: SQL DDL, JSON Schema, schema JSON/YAML, DBML, Markdown, CSV


SAAS_SOURCES = {SourceType.SALESFORCE, SourceType.HUBSPOT}
SECRET_FIELDS = ("password", "token", "client_secret")
AUTH_METHODS: dict[str, list[str]] = {
    "salesforce": ["client_credentials", "token", "refresh_token", "password", "jwt"],
    "hubspot": ["token"],
    "snowflake": ["password", "keypair", "externalbrowser", "oauth"],
}


FILE_BASED_SOURCES = {SourceType.SQLITE, SourceType.DUCKDB}


class OutputFormat(str, Enum):
    JSON = "json"
    YAML = "yaml"
    SQL = "sql"
    MARKDOWN = "markdown"
    DBML = "dbml"


FILE_EXTENSIONS = {
    OutputFormat.JSON: "json",
    OutputFormat.YAML: "yaml",
    OutputFormat.SQL: "sql",
    OutputFormat.MARKDOWN: "md",
    OutputFormat.DBML: "dbml",
}

MEDIA_TYPES = {
    OutputFormat.JSON: "application/json",
    OutputFormat.YAML: "application/x-yaml",
    OutputFormat.SQL: "application/sql",
    OutputFormat.MARKDOWN: "text/markdown",
    OutputFormat.DBML: "text/plain",
}


# --------------------------------------------------------------------------- requests

class ConnectionConfig(BaseModel):
    source_type: SourceType
    url: SecretStr | None = Field(None, description="Full SQLAlchemy / MongoDB URL. Overrides the individual fields.")
    host: str | None = None
    port: int | None = None
    database: str | None = Field(None, description="Database name; file path for sqlite/duckdb.")
    username: str | None = None
    password: SecretStr | None = None
    password_env: str | None = Field(None, description="Name of an env var holding the password (preferred over inline).")
    account: str | None = Field(None, description="Snowflake account identifier.")
    auth_method: str | None = Field(
        None, description="salesforce: client_credentials | token | refresh_token | password | jwt; "
                          "hubspot: token; snowflake: password | keypair | externalbrowser | oauth.")
    token: SecretStr | None = Field(None, description="Access token, HubSpot private app token, refresh token "
                                                      "or Snowflake OAuth token, depending on auth_method.")
    token_env: str | None = Field(None, description="Env var holding the token.")
    client_id: str | None = Field(None, description="OAuth client id / Salesforce consumer key.")
    client_secret: SecretStr | None = None
    client_secret_env: str | None = Field(None, description="Env var holding the client secret.")
    private_key_path: str | None = Field(None, description="Server-side path to a PEM private key "
                                                           "(Salesforce JWT, Snowflake key-pair).")
    options: dict[str, str] = Field(default_factory=dict, description="Extra driver params, e.g. sslmode, warehouse, "
                                                                     "role, api_version, service_name.")

    @model_validator(mode="after")
    def _check_required(self) -> "ConnectionConfig":
        if self.url is not None:
            return self
        if self.source_type in FILE_BASED_SOURCES:
            if not self.database:
                raise ValueError("'database' (file path) is required for sqlite/duckdb")
        elif self.source_type == SourceType.FILE:
            if not self.database:
                raise ValueError("A schema file source needs the file: upload it, or give its path as 'database'")
        elif self.source_type == SourceType.SNOWFLAKE:
            if not self.account:
                raise ValueError("'account' is required for snowflake")
        elif self.source_type == SourceType.HUBSPOT:
            pass                                   # token checked by check_secrets(): saved projects hold none
        elif self.source_type == SourceType.SALESFORCE:
            if not self.host:
                raise ValueError("Salesforce needs 'host': your My Domain, e.g. acme.my.salesforce.com")
            method = self.auth_method or "client_credentials"
            if method not in AUTH_METHODS["salesforce"]:
                raise ValueError(f"Unknown Salesforce auth_method '{method}'")
            if method in ("client_credentials", "refresh_token", "password", "jwt") and not self.client_id:
                raise ValueError(f"Salesforce {method} login needs 'client_id' (the connected app's consumer key)")
            if method == "jwt" and not (self.private_key_path and self.username):
                raise ValueError("Salesforce JWT login needs 'username' and 'private_key_path'")
        elif not self.host:
            raise ValueError("'host' is required when 'url' is not provided")
        return self

    def resolve_secret(self, field: str) -> str | None:
        """password | token | client_secret: inline value, else the named environment variable."""
        inline: SecretStr | None = getattr(self, field)
        if inline is not None:
            return inline.get_secret_value()
        env = getattr(self, f"{field}_env")
        if env:
            value = os.environ.get(env)
            if value is None:
                raise ValueError(f"Environment variable '{env}' is not set")
            return value
        return None

    def check_secrets(self) -> None:
        """Checks that need the secret itself (not run on stored, redacted copies)."""
        if self.source_type == SourceType.HUBSPOT and not (self.token or self.token_env):
            raise ValueError("HubSpot needs a private app access token ('token' or 'token_env')")

    def resolve_password(self) -> str | None:
        return self.resolve_secret("password")

    def inline_secrets(self) -> dict[str, str]:
        return {f: getattr(self, f).get_secret_value() for f in SECRET_FIELDS if getattr(self, f) is not None}

    def secrets(self) -> list[str]:
        """Values that must never appear in logs or error messages."""
        out = []
        for field in SECRET_FIELDS:
            try:
                value = self.resolve_secret(field)
            except ValueError:
                value = None
            if value:
                out.append(value)
        if self.url is not None:
            out.append(self.url.get_secret_value())
        return out


class ExtractOptions(BaseModel):
    include_schemas: list[str] | None = Field(None, description="Glob patterns; if set, only these schemas/databases.")
    exclude_schemas: list[str] = Field(default_factory=list)
    include_tables: list[str] | None = Field(None, description="Glob patterns on table/collection names.")
    tables: list[str] | None = Field(
        None, description='Exact tables/views to extract: "schema.table" or bare "table" (any schema). '
                          "Case-insensitive. If set, nothing else is extracted.")
    exclude_tables: list[str] = Field(default_factory=list)
    include_system_schemas: bool = False
    include_views: bool = True
    include_view_definitions: bool = False
    sample_size: int | None = Field(None, ge=1, le=100_000, description="MongoDB: documents sampled per collection.")


class ExtractRequest(BaseModel):
    connection: ConnectionConfig
    options: ExtractOptions = Field(default_factory=ExtractOptions)
    formats: list[OutputFormat] = Field(default_factory=lambda: [OutputFormat.JSON])
    name: str | None = Field(None, description="Base name for generated files.")


# --------------------------------------------------------------------------- canonical schema

class Column(BaseModel):
    name: str
    ordinal: int
    data_type: str
    generic_type: str | None = None
    nullable: bool = True
    default: str | None = None
    autoincrement: bool | None = None
    comment: str | None = None
    # documentation: from the editor or a descriptions file (SaaS connectors pre-fill business_name
    # with the source's field label; the source's own help text goes in `comment`)
    description: str | None = None
    business_name: str | None = None
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)


class ForeignKey(BaseModel):
    name: str | None = None
    columns: list[str]
    referred_schema: str | None = None
    referred_table: str
    referred_columns: list[str]
    on_delete: str | None = None
    on_update: str | None = None


class Index(BaseModel):
    name: str | None = None
    columns: list[str]
    unique: bool = False
    extras: dict[str, Any] = Field(default_factory=dict)


class Relationship(BaseModel):
    """A link that isn't a foreign-key column, e.g. a HubSpot association or a Salesforce child relationship."""
    name: str | None = None
    target_schema: str | None = None
    target_table: str
    cardinality: str = "many-to-many"
    labels: list[str] = Field(default_factory=list)


class UniqueConstraint(BaseModel):
    name: str | None = None
    columns: list[str]


class CheckConstraint(BaseModel):
    name: str | None = None
    expression: str


class Table(BaseModel):
    name: str
    comment: str | None = None
    columns: list[Column] = Field(default_factory=list)
    primary_key: list[str] = Field(default_factory=list)
    primary_key_name: str | None = None
    foreign_keys: list[ForeignKey] = Field(default_factory=list)
    indexes: list[Index] = Field(default_factory=list)
    unique_constraints: list[UniqueConstraint] = Field(default_factory=list)
    check_constraints: list[CheckConstraint] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)
    # documentation: from the editor or a descriptions file (SaaS connectors pre-fill business_name
    # with the source's field label; the source's own help text goes in `comment`)
    description: str | None = None
    business_name: str | None = None
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)


class View(BaseModel):
    name: str
    materialized: bool = False
    comment: str | None = None
    columns: list[Column] = Field(default_factory=list)
    definition: str | None = None
    # documentation: from the editor or a descriptions file (SaaS connectors pre-fill business_name
    # with the source's field label; the source's own help text goes in `comment`)
    description: str | None = None
    business_name: str | None = None
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)



class Namespace(BaseModel):
    """A schema (SQL) or database (MongoDB)."""
    name: str | None
    source: str | None = Field(None, description="Catalog source this namespace came from (multi-source output).")
    schema_name: str | None = Field(None, description="Original schema name in the source (name may be prefixed).")
    tables: list[Table] = Field(default_factory=list)
    views: list[View] = Field(default_factory=list)


class DatabaseSchema(BaseModel):
    schema_format_version: str = "1.1"
    source_type: SourceType | None = Field(None, description="None when a catalog mixes database types.")
    database: str | None = None
    server_version: str | None = None
    default_namespace: str | None = None
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    namespaces: list[Namespace] = Field(default_factory=list)
    sources: list[SourceInfo] = Field(default_factory=list, description="Set for multi-source (catalog) output.")
    warnings: list[str] = Field(default_factory=list)

    def summary(self) -> dict[str, int]:
        tables = [t for n in self.namespaces for t in n.tables]
        views = [v for n in self.namespaces for v in n.views]
        return {
            "namespaces": len(self.namespaces),
            "tables": len(tables),
            "views": len(views),
            "columns": sum(len(t.columns) for t in tables) + sum(len(v.columns) for v in views),
            "foreign_keys": sum(len(t.foreign_keys) for t in tables),
            "indexes": sum(len(t.indexes) for t in tables),
        }


class SourceInfo(BaseModel):
    """Per-source details carried in a multi-source (catalog) schema."""
    name: str
    source_type: SourceType
    database: str | None = None
    server_version: str | None = None
    default_namespace: str | None = None
    extracted_at: datetime | None = None
    error: str | None = None


DEFAULT_CLASSIFICATIONS = ["Public", "Internal", "Confidential", "Restricted", "PII", "Sensitive PII",
                           "Financial", "Health"]


class Annotation(BaseModel):
    """User edits for one table, view or column. Unset fields leave the extracted value alone."""
    description: str | None = None
    business_name: str | None = None
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)
    include: bool = True
    data_type: str | None = Field(None, description="Column only: override the extracted type.")
    nullable: bool | None = Field(None, description="Column only: override nullability.")
    primary_key: bool | None = Field(None, description="Column only: add to / remove from the primary key.")
    updated_at: datetime | None = None

    def is_empty(self) -> bool:
        return (not self.description and not self.business_name and not self.classification and not self.tags
                and self.include and self.data_type is None and self.nullable is None and self.primary_key is None)


KEY_SEP = "\x1f"


def annotation_key(source: str, namespace: str | None, obj: str, column: str | None = None) -> str:
    """Stable key for an object: source, schema, table/view[, column] joined by the ASCII unit separator."""
    parts = [source, namespace or "", obj] + ([column] if column is not None else [])
    return KEY_SEP.join(parts)


def split_key(key: str) -> tuple[str, str | None, str, str | None]:
    parts = key.split(KEY_SEP)
    if len(parts) not in (3, 4):
        raise ValueError(f"Bad annotation key: {key!r}")
    return parts[0], parts[1] or None, parts[2], parts[3] if len(parts) == 4 else None


_SOURCE_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$"


class SourceSpec(BaseModel):
    """One database in a catalog. Several sources make a multi-database extraction."""
    name: str = Field(..., pattern=_SOURCE_NAME, description="Short unique name, e.g. 'demo_hospital' or 'crm_prod'.")
    connection: ConnectionConfig
    options: ExtractOptions = Field(default_factory=ExtractOptions)
    databases: list[str] | None = Field(
        None, description="Shorthand: extract several databases on the same server; expands to one source per "
                          "database named <name>_<database>.")

    def expand(self) -> list["SourceSpec"]:
        if not self.databases:
            return [self]
        out = []
        for db in self.databases:
            conn = self.connection.model_copy(update={"database": db})
            safe = "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in db)
            out.append(SourceSpec(name=f"{self.name}_{safe}"[:63], connection=conn, options=self.options))
        return out


class CatalogRequest(BaseModel):
    name: str = Field("catalog", description="Name of the combined catalog (used for file names and titles).")
    sources: list[SourceSpec] = Field(..., min_length=1)
    annotations: dict[str, Annotation] = Field(default_factory=dict,
                                               description="Edits keyed by annotation_key (source/schema/table/column).")
    formats: list[OutputFormat] = Field(default_factory=lambda: [OutputFormat.JSON])
    continue_on_error: bool = Field(True, description="If a source fails, record the error and keep the others.")

    @model_validator(mode="after")
    def _unique(self) -> "CatalogRequest":
        names = [s.name for spec in self.sources for s in spec.expand()]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"Source names must be unique: {', '.join(dupes)}")
        return self


class DiscoveredObject(BaseModel):
    name: str
    kind: str  # table | view | materialized_view | collection | object | custom_object
    estimated_rows: int | None = None
    label: str | None = None
    selected_by_default: bool = True


class DiscoveredNamespace(BaseModel):
    name: str | None
    objects: list[DiscoveredObject] = Field(default_factory=list)


class DiscoveryResult(BaseModel):
    source_type: SourceType
    database: str | None = None
    server_version: str | None = None
    namespaces: list[DiscoveredNamespace] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- responses

class FileInfo(BaseModel):
    format: OutputFormat
    filename: str
    size_bytes: int
    download_url: str


class ExtractResponse(BaseModel):
    run_id: str
    source_type: SourceType | None
    database: str | None
    summary: dict[str, int]
    files: list[FileInfo]
    warnings: list[str]
    schema_definition: DatabaseSchema | None = None
