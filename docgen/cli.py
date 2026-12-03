"""CLI:  python -m docgen.cli schema.json --provider anthropic --domain "hospital" --out ./docs"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from .config import get_settings
from .llm import LLMConfigError
from .models import DocumentOptions, InputFormat, OutputKind, Provider
from .pipeline import run


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Document a schema: relational schema, Excel dictionary, PPT ER diagram.")
    p.add_argument("input", type=Path, help="Schema file (.json, .md, .dbml, .csv)")
    p.add_argument("--format", choices=[f.value for f in InputFormat], help="Override format detection")
    p.add_argument("--provider", choices=[x.value for x in Provider], default="heuristic")
    p.add_argument("--model", help="Model name (defaults per provider)")
    p.add_argument("--domain", help="Business context, e.g. 'hospital patient management'")
    p.add_argument("--language", default="English")
    p.add_argument("--output", action="append", dest="outputs", choices=[o.value for o in OutputKind],
                   help="Outputs to produce (repeatable; default all)")
    p.add_argument("--descriptions", type=Path, metavar="CSV",
                   help="Schema Extractor descriptions CSV to apply on top of the input (curated text wins)")
    p.add_argument("--no-infer", action="store_true", help="Don't infer missing PKs/FKs")
    p.add_argument("--overwrite", action="store_true", help="Replace descriptions that came from source comments")
    p.add_argument("--no-views", action="store_true")
    p.add_argument("--max-columns", type=int, default=14, help="Columns per table box in the ER diagram")
    p.add_argument("--ontology-iri", help="Namespace IRI for ontology terms")
    p.add_argument("--ontology-prefix", help="Turtle prefix for ontology terms")
    p.add_argument("--title")
    p.add_argument("--author")
    p.add_argument("--out", type=Path, default=Path("./docgen_output"))
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    opts = DocumentOptions(provider=a.provider, model=a.model, domain_hint=a.domain, language=a.language,
                           infer_relationships=not a.no_infer, overwrite_existing_descriptions=a.overwrite,
                           include_views=not a.no_views, max_columns_per_box=a.max_columns,
                           title=a.title, author=a.author, ontology_base_iri=a.ontology_iri,
                           ontology_prefix=a.ontology_prefix,
                           **({"outputs": a.outputs} if a.outputs else {}))

    def progress(done, total):
        if total:
            print(f"\r  documented {done}/{total} tables", end="", file=sys.stderr, flush=True)

    try:
        text = a.input.read_text(encoding="utf-8-sig")
        extra = a.descriptions.read_text(encoding="utf-8-sig") if a.descriptions else None
        schema, fmt, paths = asyncio.run(run(text, opts, get_settings(), a.out,
                                             InputFormat(a.format) if a.format else None, a.input.name, progress,
                                             descriptions=extra))
    except (ValueError, LLMConfigError, OSError) as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 1
    print(file=sys.stderr)
    print(json.dumps({"input_format": fmt.value, "summary": schema.summary(),
                      "files": [str(x) for x in paths], "warnings": schema.warnings}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
