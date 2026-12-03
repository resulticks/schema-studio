"""python -m ontoview [files...] [--dir FOLDER] [--port 8050]"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .app import create_app
from .loader import OntologyLoadError, load_paths
from .model import build_model


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ontoview", description="Interactive viewer for OWL / RDF / SKOS ontologies.")
    p.add_argument("files", nargs="*", type=Path, help="Ontology file(s) to open (merged if several)")
    p.add_argument("--dir", type=Path, help="Folder whose ontology files appear in the 'open from folder' list")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8050)
    p.add_argument("--debug", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    initial = None
    if a.files:
        try:
            graph, msgs = load_paths(a.files)
        except (OntologyLoadError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        initial = build_model(graph, msgs)
        for m in msgs:
            print(m)
    folder = a.dir or (a.files[0].parent if a.files else None)
    app = create_app(initial, folder.resolve() if folder else None)
    print(f"OntoView running at http://{a.host}:{a.port}")
    app.run(host=a.host, port=a.port, debug=a.debug)
    return 0


if __name__ == "__main__":
    sys.exit(main())
