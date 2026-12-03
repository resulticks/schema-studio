"""Canonical relational schema model (compatible with schema-extractor JSON v1.0) plus documentation fields."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class InputFormat(str, Enum):
    JSON = "json"
    MARKDOWN = "markdown"
    DBML = "dbml"
    CSV = "csv"


class Provider(str, Enum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GEMINI = "gemini"
    HOSTED = "hosted"
    HEURISTIC = "heuristic"   # offline: rule-based names/descriptions, no LLM


class OutputKind(str, Enum):
    JSON = "json"     # enriched canonical schema
    SQL = "sql"       # DDL with COMMENT ON descriptions
    DBML = "dbml"     # with notes
    XLSX = "xlsx"     # data dictionary
    PPTX = "pptx"     # editable ER diagram
    TTL = "ttl"       # OWL 2 ontology, Turtle
    OWL = "owl"       # OWL 2 ontology, RDF/XML (Protégé)


PII_CATEGORIES = ["none", "direct_identifier", "quasi_identifier", "contact", "financial", "health", "sensitive"]


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Column(_Base):
    name: str
    ordinal: int = 0
    data_type: str = "UNKNOWN"
    generic_type: str | None = None
    nullable: bool = True
    default: str | None = None
    autoincrement: bool | None = None
    comment: str | None = None
    # documentation
    business_name: str | None = None
    description: str | None = None
    pii_category: str | None = None
    description_source: str | None = None   # curated | source | llm | heuristic
    name_source: str | None = None          # curated | llm | heuristic  (curated: came with the input)
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)


class ForeignKey(_Base):
    name: str | None = None
    columns: list[str]
    referred_schema: str | None = None
    referred_table: str
    referred_columns: list[str] = Field(default_factory=list)
    on_delete: str | None = None
    on_update: str | None = None
    inferred: bool = False
    confidence: float | None = None


class Index(_Base):
    name: str | None = None
    columns: list[str] = Field(default_factory=list)
    unique: bool = False


class Relationship(_Base):
    """Link without a foreign-key column, e.g. a HubSpot association (many-to-many)."""
    name: str | None = None
    target_schema: str | None = None
    target_table: str
    cardinality: str = "many-to-many"
    labels: list[str] = Field(default_factory=list)


class UniqueConstraint(_Base):
    name: str | None = None
    columns: list[str] = Field(default_factory=list)


class CheckConstraint(_Base):
    name: str | None = None
    expression: str = ""


class Table(_Base):
    name: str
    comment: str | None = None
    columns: list[Column] = Field(default_factory=list)
    primary_key: list[str] = Field(default_factory=list)
    primary_key_name: str | None = None
    primary_key_inferred: bool = False
    foreign_keys: list[ForeignKey] = Field(default_factory=list)
    indexes: list[Index] = Field(default_factory=list)
    unique_constraints: list[UniqueConstraint] = Field(default_factory=list)
    check_constraints: list[CheckConstraint] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)
    # documentation
    business_name: str | None = None
    description: str | None = None
    domain: str | None = None
    description_source: str | None = None
    name_source: str | None = None
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)
    is_view: bool = False
    extras: dict[str, Any] = Field(default_factory=dict)

    def column(self, name: str) -> Column | None:
        lname = name.lower()
        return next((c for c in self.columns if c.name.lower() == lname), None)


class View(_Base):
    name: str
    materialized: bool = False
    comment: str | None = None
    columns: list[Column] = Field(default_factory=list)
    definition: str | None = None
    business_name: str | None = None
    description: str | None = None
    classification: str | None = None
    tags: list[str] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)


class SourceInfo(_Base):
    """One source system of a multi-source (catalog) schema from Schema Extractor 1.2+."""
    name: str
    source_type: str | None = None
    database: str | None = None
    server_version: str | None = None


SAAS_TYPES = {"salesforce", "hubspot"}
SOURCE_LABELS = {"postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB", "mssql": "SQL Server",
                 "oracle": "Oracle", "sqlite": "SQLite", "duckdb": "DuckDB", "snowflake": "Snowflake",
                 "clickhouse": "ClickHouse", "mongodb": "MongoDB", "salesforce": "Salesforce", "hubspot": "HubSpot",
                 "file": "Schema file"}


class Namespace(_Base):
    name: str | None = None
    source: str | None = None          # catalog source this schema belongs to
    schema_name: str | None = None     # the schema's own name in that source
    tables: list[Table] = Field(default_factory=list)
    views: list[View] = Field(default_factory=list)


class DatabaseSchema(_Base):
    schema_format_version: str = "1.0"
    source_type: str | None = None
    database: str | None = None
    server_version: str | None = None
    default_namespace: str | None = None
    extracted_at: datetime | None = None
    documented_at: datetime | None = None
    documentation: dict[str, Any] = Field(default_factory=dict)  # provider, model, domain hint...
    namespaces: list[Namespace] = Field(default_factory=list)
    sources: list[SourceInfo] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    # ---- helpers
    def source_of(self, ns: Namespace) -> str | None:
        """Source name of a namespace ('' grouping for single-source schemas)."""
        return ns.source

    def source_type_of(self, ns: Namespace) -> str | None:
        if ns.source:
            info = next((s for s in self.sources if s.name == ns.source), None)
            if info and info.source_type:
                return info.source_type
        return self.source_type

    def schema_label(self, ns: Namespace) -> str:
        """The schema name as the source knows it (without the source prefix)."""
        return ns.schema_name or (ns.name.split(".", 1)[1] if ns.source and ns.name and ns.name.startswith(ns.source + ".")
                                  else ns.name) or ""

    def is_multi_source(self) -> bool:
        return len({ns.source for ns in self.namespaces if ns.source}) > 1
    def all_tables(self) -> list[tuple[Namespace, Table]]:
        return [(ns, t) for ns in self.namespaces for t in ns.tables]

    def find_table(self, name: str, schema: str | None = None, source: str | None = None
                   ) -> tuple[Namespace, Table] | None:
        """Resolve a table reference; `source` keeps the search inside one source system."""
        lname = name.lower()
        hits = [(ns, t) for ns, t in self.all_tables() if t.name.lower() == lname]
        if source is not None:
            hits = [(ns, t) for ns, t in hits if ns.source == source] or \
                ([] if any(ns.source for ns in self.namespaces) else hits)
        if schema is not None:
            exact = [(ns, t) for ns, t in hits if (ns.name or "").lower() == schema.lower()]
            if exact:
                return exact[0]
            plain = [(ns, t) for ns, t in hits if self.schema_label(ns).lower() == schema.lower()]
            if plain:
                return plain[0]
        return hits[0] if hits else None

    def summary(self) -> dict[str, int]:
        tables = [t for _, t in self.all_tables()]
        fks = [fk for t in tables for fk in t.foreign_keys]
        return {
            "namespaces": len(self.namespaces),
            "tables": len(tables),
            "columns": sum(len(t.columns) for t in tables),
            "foreign_keys_declared": sum(1 for f in fks if not f.inferred),
            "foreign_keys_inferred": sum(1 for f in fks if f.inferred),
            "associations": sum(len(t.relationships) for t in tables) // 2,
            "sources": len({ns.source for ns in self.namespaces if ns.source}) or 1,
        }

    def touch_documented(self) -> None:
        self.documented_at = datetime.now(timezone.utc)


# --------------------------------------------------------------------------- requests / jobs

class DocumentOptions(BaseModel):
    provider: Provider = Provider.HEURISTIC
    model: str | None = Field(None, description="Override the provider's default model.")
    domain_hint: str | None = Field(None, description="Business context, e.g. 'hospital patient management'.")
    language: str = "English"
    infer_relationships: bool = True
    overwrite_existing_descriptions: bool = Field(
        False, description="If false, comments already present in the source are kept as descriptions.")
    include_views: bool = True
    outputs: list[OutputKind] = Field(default_factory=lambda: list(OutputKind))
    max_columns_per_box: int = Field(14, ge=3, le=60, description="ER diagram: columns shown per table box.")
    ontology_base_iri: str | None = Field(
        None, description="Namespace IRI for ontology terms, e.g. https://ontology.example.com/hospital#")
    ontology_prefix: str | None = Field(None, description="Turtle prefix for ontology terms (default: from database name).")
    title: str | None = Field(None, description="Title for the ER diagram / workbook / ontology.")
    author: str | None = Field(None, description="Optional 'Prepared by' line.")


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class JobInfo(BaseModel):
    job_id: str
    status: JobStatus
    input_filename: str | None = None
    input_format: InputFormat | None = None
    provider: Provider
    model: str | None = None
    progress: dict[str, int] = Field(default_factory=dict)
    summary: dict[str, int] = Field(default_factory=dict)
    files: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
