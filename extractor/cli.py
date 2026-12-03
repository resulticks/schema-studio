"""Command-line entry point for batch / CI use.

Single database (as before):
    python -m extractor.cli --source sqlite --database ./app.db --format markdown
    python -m extractor.cli --source file --database ./schema.sql --dialect postgres --format json
    python -m extractor.cli --source duckdb --database ./wh.duckdb --select sales.orders --select sales.customers

Several databases and tables in one run (catalog file, see examples/catalog.json):
    python -m extractor.cli --catalog examples/catalog.json --format json --format markdown

Descriptions round trip (fill in the CSV in Excel, then feed it back):
    python -m extractor.cli --catalog catalog.json --export-descriptions descriptions.csv
    python -m extractor.cli --catalog catalog.json --descriptions descriptions.csv --format markdown --format sql

Editor UI:
    python -m extractor.cli --ui            # http://127.0.0.1:8080
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .catalog import coverage, merge
from .descriptions import export_csv, import_csv
from .extractors import ExtractionError
from .models import (
    CatalogRequest, ConnectionConfig, ExtractOptions, ExtractRequest, OutputFormat, SourceSpec, SourceType,
)
from .service import extract_catalog, extract_schema, extract_source, sanitize, write_outputs


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Extract database schemas into schema files.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    g = p.add_argument_group("input (pick one)")
    g.add_argument("--catalog", type=Path, help="JSON catalog: several sources, table selections, annotations")
    g.add_argument("--config", type=Path, help="JSON file containing a single-source ExtractRequest body")
    g.add_argument("--source", choices=[s.value for s in SourceType], help="Single source type")
    g.add_argument("--ui", action="store_true", help="Start the editor web UI instead of extracting")

    c = p.add_argument_group("single-source connection")
    c.add_argument("--url", help="Connection URL (prefer --password-env over embedding passwords)")
    c.add_argument("--host")
    c.add_argument("--port", type=int)
    c.add_argument("--database")
    c.add_argument("--username")
    c.add_argument("--password-env", help="Env var holding the password")
    c.add_argument("--file-format", choices=["auto", "sql", "json_schema", "schema_json", "dbml", "markdown", "csv"],
                   help="With --source file: the schema file's format (default: detect)")
    c.add_argument("--dialect", help="With --source file and SQL DDL: postgres, mysql, tsql, oracle, snowflake, "
                                     "bigquery, redshift, duckdb, sqlite, ... (default: generic)")

    f = p.add_argument_group("selection")
    f.add_argument("--schema", action="append", dest="schemas", help="Schema to include (repeatable, globs ok)")
    f.add_argument("--table", action="append", dest="tables", help="Table name pattern (repeatable, globs ok)")
    f.add_argument("--select", action="append", dest="select",
                   help='Exact table/view to extract, "schema.table" or "table" (repeatable)')
    f.add_argument("--view-definitions", action="store_true")

    d = p.add_argument_group("descriptions")
    d.add_argument("--descriptions", type=Path, help="CSV of descriptions to apply (from --export-descriptions)")
    d.add_argument("--export-descriptions", type=Path, metavar="CSV",
                   help="Write a CSV of every table/view/column to fill in, then exit")

    o = p.add_argument_group("output")
    o.add_argument("--format", action="append", dest="formats", choices=[f.value for f in OutputFormat])
    o.add_argument("--out", type=Path, default=Path("./schema_output"))
    o.add_argument("--name", help="Base name for the output files")
    o.add_argument("--host-ui", default="127.0.0.1", help="UI bind address (with --ui)")
    o.add_argument("--port-ui", type=int, default=8080, help="UI port (with --ui)")
    return p


def _catalog_from_args(args, p) -> CatalogRequest:
    if args.catalog:
        req = CatalogRequest.model_validate(json.loads(args.catalog.read_text(encoding="utf-8")))
    elif args.config:
        single = ExtractRequest.model_validate(json.loads(args.config.read_text(encoding="utf-8")))
        req = CatalogRequest(name=single.name or "schema",
                             sources=[SourceSpec(name="source", connection=single.connection, options=single.options)],
                             formats=single.formats)
    elif args.source:
        file_opts = {k: v for k, v in (("format", args.file_format), ("dialect", args.dialect)) if v}
        conn = ConnectionConfig(source_type=args.source, url=args.url, host=args.host, port=args.port,
                                database=args.database, username=args.username, password_env=args.password_env,
                                options=file_opts)
        opts = ExtractOptions(include_schemas=args.schemas, include_tables=args.tables, tables=args.select,
                              include_view_definitions=args.view_definitions)
        req = CatalogRequest(name=args.name or "schema", sources=[SourceSpec(name="source", connection=conn,
                                                                             options=opts)])
    else:
        p.error("one of --catalog, --config, --source or --ui is required")
    if args.formats:
        req.formats = [OutputFormat(f) for f in args.formats]
    return req


def main(argv: list[str] | None = None) -> int:
    p = _parser()
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.ui:
        import uvicorn
        print(f"Schema Extractor editor at http://{args.host_ui}:{args.port_ui}")
        uvicorn.run("extractor.main:app", host=args.host_ui, port=args.port_ui)
        return 0

    req = _catalog_from_args(args, p)
    secrets = [x for spec in req.sources for x in spec.connection.secrets()]
    specs = [s for spec in req.sources for s in spec.expand()]
    single_plain = len(specs) == 1 and not args.catalog

    try:
        if args.export_descriptions or args.descriptions:
            # extract once, then use the raw schemas for the descriptions file
            parts = []
            for spec in specs:
                schema, err = extract_source(spec)
                if err and not req.continue_on_error:
                    raise ExtractionError(f"{spec.name}: {err}")
                parts.append((spec.name, schema, err))
            raw = [(n, s) for n, s, _ in parts if s is not None]
            if not raw:
                raise ExtractionError("; ".join(f"{n}: {e}" for n, _, e in parts))
            if args.export_descriptions:
                text = export_csv(raw, req.annotations)
                args.export_descriptions.write_text(text, encoding="utf-8")
                n_rows = text.count("\r\n") - 1
                print(json.dumps({"descriptions_template": str(args.export_descriptions), "rows": n_rows}, indent=2))
                return 0
            result = import_csv(args.descriptions.read_text(encoding="utf-8-sig"), raw, req.annotations)
            print(f"descriptions: {result['updated']} updated, {len(result['unmatched'])} unmatched, "
                  f"{len(result['ambiguous'])} ambiguous", file=sys.stderr)
            schema = merge(req.name, parts, req.annotations)
            status = {n: {"ok": e is None, "error": e} for n, _, e in parts}
        elif single_plain and not req.annotations:
            schema = extract_schema(ExtractRequest(connection=specs[0].connection, options=specs[0].options))
            status = {specs[0].name: {"ok": True, "error": None}}
        else:
            schema, status = extract_catalog(req)
    except (ExtractionError, ValueError) as exc:
        print(f"error: {sanitize(str(exc), secrets)}", file=sys.stderr)
        return 1

    _, paths = write_outputs(schema, req.formats, args.out, args.name or req.name)
    print(json.dumps({"sources": status, "summary": schema.summary(), "coverage": coverage(schema),
                      "files": [str(x) for x in paths], "warnings": schema.warnings}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
