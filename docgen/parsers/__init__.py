"""Format detection and dispatch."""
from __future__ import annotations

import re
from pathlib import Path

from ..models import DatabaseSchema, InputFormat
from .csv_parser import parse_csv
from .dbml_parser import parse_dbml
from .json_parser import parse_json
from .markdown_parser import parse_markdown

_EXT = {".json": InputFormat.JSON, ".md": InputFormat.MARKDOWN, ".markdown": InputFormat.MARKDOWN,
        ".dbml": InputFormat.DBML, ".csv": InputFormat.CSV, ".tsv": InputFormat.CSV, ".txt": None}


def detect_format(text: str, filename: str | None = None) -> InputFormat:
    if filename and (fmt := _EXT.get(Path(filename).suffix.lower())):
        return fmt
    head = text.lstrip()[:5000]
    if head[:1] in "{[":
        return InputFormat.JSON
    if re.search(r"^\s*Table\s+\S+.*\{", head, re.M | re.I):
        return InputFormat.DBML
    if re.search(r"^\s*\|.*\|\s*$", head, re.M) and re.search(r"^#", head, re.M):
        return InputFormat.MARKDOWN
    return InputFormat.CSV


_PARSERS = {InputFormat.JSON: parse_json, InputFormat.MARKDOWN: parse_markdown,
            InputFormat.DBML: parse_dbml, InputFormat.CSV: parse_csv}


def _mark(obj) -> None:
    if obj.description and not obj.description_source:
        obj.description_source = "curated"          # written by a person (e.g. the Schema Extractor editor)
    elif obj.comment and not obj.description:
        obj.description, obj.description_source = obj.comment, "source"   # database / CRM comment or help text
    if obj.business_name and not obj.name_source:
        obj.name_source = "curated"


def mark_provenance(schema: DatabaseSchema) -> None:
    """Record where each description and business name came from, so nothing written by a person or
    stored in the source is overwritten later. Already-documented input (DocGen's own JSON) keeps its tags."""
    for _, t in schema.all_tables():
        _mark(t)
        for c in t.columns:
            _mark(c)


def parse_schema(text: str, fmt: InputFormat | None = None, filename: str | None = None,
                 include_views: bool = True) -> tuple[DatabaseSchema, InputFormat]:
    fmt = fmt or detect_format(text, filename)
    schema = _PARSERS[fmt](text)
    if not include_views:
        for ns in schema.namespaces:
            ns.tables = [t for t in ns.tables if not t.is_view]
    if not schema.database and filename:
        schema.database = Path(filename).stem
    mark_provenance(schema)
    return schema, fmt


__all__ = ["detect_format", "parse_schema"]
