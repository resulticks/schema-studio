"""End-to-end: parse -> infer -> document (LLM) -> write outputs. Shared by API and CLI."""
from __future__ import annotations

import logging
import re
from pathlib import Path

from .config import Settings
from .enrich import ProgressFn, document_schema
from .inference import infer_relationships
from .models import DatabaseSchema, DocumentOptions, InputFormat, OutputKind
from .outputs.er_pptx import build_er_pptx
from .outputs.excel import build_workbook
from .outputs.ontology import OntologyNames, build_graph, to_rdfxml, to_turtle
from .outputs.relational import to_dbml, to_json, to_sql
from .parsers import parse_schema
from .parsers.csv_parser import apply_descriptions

log = logging.getLogger(__name__)

SUFFIX = {OutputKind.JSON: "schema.json", OutputKind.SQL: "schema.sql", OutputKind.DBML: "schema.dbml",
          OutputKind.XLSX: "data_dictionary.xlsx", OutputKind.PPTX: "er_diagram.pptx",
          OutputKind.TTL: "ontology.ttl", OutputKind.OWL: "ontology.owl"}


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:60] or "schema"


def prepare(text: str, opts: DocumentOptions, fmt: InputFormat | None = None,
            filename: str | None = None, descriptions: str | None = None) -> tuple[DatabaseSchema, InputFormat, dict]:
    schema, fmt = parse_schema(text, fmt, filename, include_views=opts.include_views)
    if descriptions:          # Schema Extractor descriptions sheet (or any table/column/description CSV)
        result = apply_descriptions(schema, descriptions)
        log.info("Applied descriptions: %s updated, %s dropped", result["updated"], result["dropped"])
    stats = infer_relationships(schema) if opts.infer_relationships else {}
    return schema, fmt, stats


def write_outputs(schema: DatabaseSchema, opts: DocumentOptions, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = slug(schema.database or "schema")
    names = OntologyNames(schema, opts.ontology_base_iri, opts.ontology_prefix)
    graph = None
    paths = []
    for kind in dict.fromkeys(opts.outputs):
        path = out_dir / f"{base}_{SUFFIX[kind]}"
        if kind == OutputKind.JSON:
            path.write_text(to_json(schema), encoding="utf-8")
        elif kind == OutputKind.SQL:
            path.write_text(to_sql(schema), encoding="utf-8")
        elif kind == OutputKind.DBML:
            path.write_text(to_dbml(schema), encoding="utf-8")
        elif kind == OutputKind.XLSX:
            build_workbook(schema, path, opts.title, opts.author, names)
        elif kind == OutputKind.PPTX:
            build_er_pptx(schema, path, opts.max_columns_per_box, opts.title, opts.author)
        elif kind in (OutputKind.TTL, OutputKind.OWL):
            graph = graph or build_graph(schema, names, opts.title, opts.author)
            path.write_text(to_turtle(graph) if kind == OutputKind.TTL else to_rdfxml(graph), encoding="utf-8")
        paths.append(path)
    return paths


async def run(text: str, opts: DocumentOptions, settings: Settings, out_dir: Path,
              fmt: InputFormat | None = None, filename: str | None = None,
              progress: ProgressFn | None = None, http=None,
              descriptions: str | None = None) -> tuple[DatabaseSchema, InputFormat, list[Path]]:
    schema, fmt, stats = prepare(text, opts, fmt, filename, descriptions)
    log.info("Parsed %s as %s: %s; inference %s", filename, fmt.value, schema.summary(), stats)
    schema = await document_schema(schema, opts, settings, progress, http)
    return schema, fmt, write_outputs(schema, opts, out_dir)
