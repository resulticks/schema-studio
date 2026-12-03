"""Load ontology files (Turtle, RDF/XML/OWL, N-Triples, N3, JSON-LD, TriG) into one rdflib Graph."""
from __future__ import annotations

import warnings
from pathlib import Path

import rdflib
from rdflib.util import guess_format

EXT_FORMATS = {".ttl": "turtle", ".owl": "xml", ".rdf": "xml", ".xml": "xml", ".nt": "nt", ".n3": "n3",
               ".jsonld": "json-ld", ".json": "json-ld", ".trig": "trig", ".nq": "nquads", ".omn": None}
SUPPORTED = sorted(e for e, f in EXT_FORMATS.items() if f)
TRY_ORDER = ["turtle", "xml", "json-ld", "nt", "n3", "trig"]


class OntologyLoadError(ValueError):
    pass


def _parse(graph: rdflib.Graph, data: str | bytes, name: str) -> str:
    ext = Path(name).suffix.lower()
    first = EXT_FORMATS.get(ext) or guess_format(name)
    candidates = [first] + [f for f in TRY_ORDER if f != first] if first else TRY_ORDER
    errors = []
    for fmt in candidates:
        trial = rdflib.Graph()
        try:
            with warnings.catch_warnings():          # rdflib's own deprecation noise from some parsers
                warnings.simplefilter("ignore", DeprecationWarning)
                trial.parse(data=data, format=fmt)
        except Exception as exc:  # noqa: BLE001 - rdflib raises many parser-specific types
            errors.append(f"{fmt}: {str(exc).splitlines()[0][:120]}")
            continue
        if len(trial) == 0 and fmt != candidates[-1]:
            continue
        for prefix, ns in trial.namespace_manager.namespaces():
            graph.bind(prefix, ns, override=False, replace=False)
        graph += trial
        return fmt
    raise OntologyLoadError(f"Could not parse {name}. Tried " + "; ".join(errors[:4]))


def load(sources: list[tuple[str, str | bytes]]) -> tuple[rdflib.Graph, list[str]]:
    """sources: (filename, content). Returns the merged graph and a log of what was parsed."""
    graph = rdflib.Graph()
    log = []
    for name, data in sources:
        if isinstance(data, bytes):
            try:
                data = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                data = data.decode("latin-1")
        before = len(graph)
        fmt = _parse(graph, data, name)
        log.append(f"{name}: {len(graph) - before:,} triples ({fmt})")
    if len(graph) == 0:
        raise OntologyLoadError("No triples found")
    return graph, log


def load_paths(paths: list[Path]) -> tuple[rdflib.Graph, list[str]]:
    return load([(p.name, p.read_bytes()) for p in paths])
