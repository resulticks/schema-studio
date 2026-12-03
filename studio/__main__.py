"""RESUL - Schema Manager (schema-studio) command line.

    python -m studio serve                       # everything in one service: http://127.0.0.1:8080
    python -m studio extract  ...                # Schema Extractor CLI   (python -m studio extract -h)
    python -m studio document ...                # Schema DocGen CLI      (python -m studio document -h)
    python -m studio view     ...                # OntoView viewer        (python -m studio view -h)
    python -m studio pipeline ...                # extract -> document -> (optionally) view, in one go
    python -m studio demo-crm --port 8765        # fake Salesforce + HubSpot APIs for trying the CRM sources
    python -m studio drivers                     # which database drivers are installed, and how to add the rest

pipeline takes the extractor's source options (--source/--database/... or --catalog) plus these DocGen ones:
--provider --model --domain --language --title --author --overwrite --descriptions, and --view to open the
ontology when done. Example:

    python -m studio pipeline --source sqlite --database hospital.db --provider anthropic \\
        --domain "hospital patient management" --out ./hospital_docs --view
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

USAGE = __doc__


def _serve(argv: list[str]) -> int:
    from .settings import StudioSettings

    s = StudioSettings()
    p = argparse.ArgumentParser(prog="studio serve", description="Run RESUL - Schema Manager (editor, DocGen, OntoView).")
    p.add_argument("--host", default=s.host)
    p.add_argument("--port", type=int, default=s.port)
    p.add_argument("--reload", action="store_true", help="Restart on code changes (development)")
    a = p.parse_args(argv)
    import uvicorn

    from . import PRODUCT

    print(f"{PRODUCT} at http://{a.host}:{a.port}   (viewer: /ontoview/   APIs: /docs, /docgen/docs)")
    uvicorn.run("studio.main:app", host=a.host, port=a.port, reload=a.reload)
    return 0


EXTRAS = {"snowflake": "cryptography (key-pair login)", "salesforce": "pyjwt + cryptography (JWT login only)"}


def _drivers(argv: list[str]) -> int:
    """Print each source type, whether its driver is installed, and the pip command for the missing ones."""
    from importlib.util import find_spec

    from extractor.extractors import driver_available, driver_package
    from extractor.models import SourceType

    rows, missing = [], []
    for st in SourceType:
        ok = driver_available(st)
        pkg = driver_package(st)
        extra = EXTRAS.get(st.value, "")
        if st.value == "snowflake" and find_spec("cryptography") is None:
            extra += " - not installed"
        rows.append((st.value, "installed" if ok else "MISSING", pkg, extra))
        if not ok and pkg not in missing:
            missing.append(pkg)
    width = max(len(r[2]) for r in rows)
    print(f"{'Source':<12} {'Driver':<10} {'Package':<{width}}  Optional extras")
    for name, state, pkg, extra in rows:
        print(f"{name:<12} {state:<10} {pkg:<{width}}  {extra}")
    if missing:
        quoted = " ".join(f'"{m}"' if "[" in m else m for m in missing)
        print(f"\nInstall everything:  pip install -r requirements-drivers.txt\nOr only these:       pip install {quoted}")
    else:
        print("\nAll drivers are installed.")
    return 0


def _pipeline(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="studio pipeline", add_help=False)
    for flag in ("--provider", "--model", "--domain", "--language", "--title", "--author", "--ontology-iri",
                 "--ontology-prefix"):
        p.add_argument(flag)
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--view", action="store_true", help="Open the ontology in OntoView when done")
    p.add_argument("--view-port", type=int, default=8050)
    p.add_argument("--out", type=Path, default=Path("./studio_output"))
    p.add_argument("-h", "--help", action="store_true")
    a, rest = p.parse_known_args(argv)
    if a.help:
        print(USAGE)
        return 0

    from docgen.cli import main as document
    from extractor.cli import main as extract

    schema_dir, docs_dir = a.out / "schema", a.out / "docs"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = extract([*rest, "--format", "json", "--format", "markdown", "--out", str(schema_dir)])
    if code:
        sys.stdout.write(buf.getvalue())
        return code
    result = json.loads(buf.getvalue())
    catalog = next(Path(f) for f in result["files"] if f.endswith(".json"))
    print(f"1/2 extracted {result['summary'].get('tables', '?')} tables -> {catalog}", file=sys.stderr)

    doc_args = [str(catalog), "--out", str(docs_dir)]
    for flag in ("provider", "model", "domain", "language", "title", "author", "ontology_iri", "ontology_prefix"):
        if getattr(a, flag):
            doc_args += [f"--{flag.replace('_', '-')}", getattr(a, flag)]
    if a.overwrite:
        doc_args.append("--overwrite")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = document(doc_args)
    if code:
        sys.stdout.write(buf.getvalue())
        return code
    docs = json.loads(buf.getvalue())
    files = result["files"] + docs.get("files", [])
    print(json.dumps({"summary": docs.get("summary"), "files": files, "warnings": docs.get("warnings", [])},
                     indent=2, default=str))
    ttl = next((f for f in docs.get("files", []) if f.endswith(".ttl")), None)
    if a.view and ttl:
        from ontoview.__main__ import main as view
        return view([ttl, "--port", str(a.view_port)])
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    cmd, rest = argv[0], argv[1:]
    from .settings import load_env_file

    load_env_file()                 # .env values (LLM keys, database passwords) for every command
    if cmd == "serve":
        return _serve(rest)
    if cmd == "extract":
        from extractor.cli import main as extract
        return extract(rest)
    if cmd == "document":
        from docgen.cli import main as document
        return document(rest)
    if cmd == "view":
        from ontoview.__main__ import main as view
        return view(rest)
    if cmd == "pipeline":
        return _pipeline(rest)
    if cmd == "drivers":
        return _drivers(rest)
    if cmd == "demo-crm":
        q = argparse.ArgumentParser(prog="studio demo-crm")
        q.add_argument("--port", type=int, default=8765)
        port = q.parse_args(rest).port
        import uvicorn

        from .demo_crm import app
        print(f"Demo Salesforce + HubSpot APIs at http://127.0.0.1:{port}")
        uvicorn.run(app, host="127.0.0.1", port=port)
        return 0
    print(f"unknown command {cmd!r}\n\n{USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
