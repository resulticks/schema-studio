"""Turn an RDF/OWL/SKOS graph into a node-link model for display.

Nodes: classes, external classes (referenced but not defined, e.g. fhir:Patient),
named individuals, SKOS concept schemes and concepts.
Edges: subclass, object property (domain -> range, unions expanded), OWL restrictions,
equivalence/disjointness, SKOS mappings, instance-of, individual assertions, SKOS
hierarchy/membership, and any other IRI-to-IRI link between displayed nodes.
Datatype properties are attached to their domain class as attributes, with all their
annotations (e.g. sourceTable, sensitivity, fillRate) kept for the details panel.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import rdflib
from rdflib import Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

NodeKind = str   # class | external | individual | scheme | concept
EdgeKind = str

EDGE_KINDS: dict[EdgeKind, str] = {
    "subclass": "Subclass of",
    "object_property": "Object properties",
    "restriction": "Restrictions",
    "equivalent": "Equivalent classes",
    "disjoint": "Disjoint classes",
    "mapping": "Alignments (skos:*Match)",
    "instance": "Instance of",
    "assertion": "Individual relations",
    "skos": "SKOS hierarchy / scheme",
    "codelist": "Code lists",
    "other": "Other links",
}
NODE_KINDS = {"class": "Class", "external": "External class", "individual": "Individual",
              "scheme": "Concept scheme", "concept": "Concept"}

MAPPING_PREDICATES = {SKOS.closeMatch: "closeMatch", SKOS.exactMatch: "exactMatch", SKOS.broadMatch: "broadMatch",
                      SKOS.narrowMatch: "narrowMatch", SKOS.relatedMatch: "relatedMatch",
                      OWL.sameAs: "sameAs", RDFS.seeAlso: "seeAlso"}
OBJECT_PROPERTY_TYPES = {OWL.ObjectProperty, OWL.TransitiveProperty, OWL.SymmetricProperty,
                         OWL.FunctionalProperty, OWL.InverseFunctionalProperty, OWL.AsymmetricProperty,
                         OWL.ReflexiveProperty, OWL.IrreflexiveProperty}
BUILTIN_NS = (str(RDF), str(RDFS), str(OWL), str(XSD), str(SKOS))
STRUCTURAL = {RDF.type, RDFS.subClassOf, RDFS.domain, RDFS.range, RDFS.label, RDFS.comment, OWL.equivalentClass,
              OWL.disjointWith, OWL.inverseOf, RDFS.subPropertyOf, SKOS.inScheme, SKOS.broader, SKOS.narrower,
              SKOS.topConceptOf, SKOS.hasTopConcept, SKOS.prefLabel, SKOS.altLabel, SKOS.definition,
              SKOS.notation, *MAPPING_PREDICATES}


@dataclass
class Node:
    id: str
    label: str
    kind: NodeKind
    ns: str
    qname: str
    comment: str = ""


@dataclass
class Edge:
    id: str
    source: str
    target: str
    kind: EdgeKind
    label: str
    predicate: str = ""
    detail: str = ""


@dataclass
class OntologyModel:
    graph: rdflib.Graph
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    attributes: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    unattached_properties: list[str] = field(default_factory=list)
    title: str = ""
    load_log: list[str] = field(default_factory=list)

    _derived: dict[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------------ naming
    def qname(self, uri: URIRef) -> str:
        s = str(uri)
        try:
            prefix, ns, local = self.graph.namespace_manager.compute_qname(s, generate=False)
            if prefix and local:
                return f"{prefix}:{local}"
        except Exception:  # noqa: BLE001 - rdflib raises several types for unbound namespaces
            pass
        ns, local = _split_iri(s)
        if not ns:
            return local
        return f"{self._prefix_for(ns)}:{local}"

    def _prefix_for(self, ns: str) -> str:
        """Readable prefix for a namespace the file did not bind: .../healthcare# -> healthcare."""
        if ns in self._derived:
            return self._derived[ns]
        for prefix, bound in self.graph.namespace_manager.namespaces():
            if str(bound) == ns and prefix:
                self._derived[ns] = prefix
                return prefix
        import re
        path = re.sub(r"^[a-z]+://", "", ns).rstrip("#/")
        parts = [p for p in re.split(r"[/#:]", path) if p and not re.fullmatch(r"v?\d+(\.\d+)*", p)]
        base = re.sub(r"[^A-Za-z0-9]", "", parts[-1] if parts else "ns").lower()[:16] or "ns"
        if base[0].isdigit():
            base = "ns" + base
        prefix, i = base, 2
        taken = set(self._derived.values()) | {p for p, _ in self.graph.namespace_manager.namespaces()}
        while prefix in taken:
            prefix, i = f"{base}{i}", i + 1
        self._derived[ns] = prefix
        return prefix

    def prefix(self, uri: URIRef) -> str:
        q = self.qname(uri)
        return q.split(":", 1)[0] if ":" in q else "(default)"

    def label(self, uri: URIRef) -> str:
        return _best_literal(self.graph, uri, (RDFS.label, SKOS.prefLabel)) or _local(uri)

    def comment(self, uri: URIRef) -> str:
        return _best_literal(self.graph, uri, (RDFS.comment, SKOS.definition, URIRef("http://purl.org/dc/terms/description"))) or ""

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict[str, int]:
        g = self.graph
        kinds = defaultdict(int)
        for n in self.nodes.values():
            kinds[n.kind] += 1
        return {
            "triples": len(g),
            "classes": kinds["class"],
            "external classes": kinds["external"],
            "object properties": len(_object_properties(g)),
            "datatype properties": len(set(g.subjects(RDF.type, OWL.DatatypeProperty))),
            "individuals": kinds["individual"],
            "concept schemes": kinds["scheme"],
            "concepts": kinds["concept"],
            "relations": len(self.edges),
        }

    def namespaces(self) -> list[tuple[str, int]]:
        counts = defaultdict(int)
        for n in self.nodes.values():
            counts[n.ns] += 1
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def _split_iri(s: str) -> tuple[str, str]:
    """IRI -> (namespace, local name), splitting at the last '#' or '/'."""
    for sep in ("#", "/"):
        idx = s.rstrip(sep).rfind(sep)
        if idx > 0 and idx < len(s) - 1:
            return s[: idx + 1], s[idx + 1:]
    return "", s


def _local(uri) -> str:
    s = str(uri)
    for sep in ("#", "/", ":"):
        if sep in s.rstrip(sep):
            s = s.rstrip(sep).rsplit(sep, 1)[-1]
            break
    return s or str(uri)


def _best_literal(g: rdflib.Graph, uri, preds) -> str | None:
    for p in preds:
        vals = [o for o in g.objects(uri, p) if isinstance(o, Literal)]
        if vals:
            for lang in ("en", None):
                hit = next((v for v in vals if (v.language or None) == lang or (lang == "en" and (v.language or "").startswith("en"))), None)
                if hit is not None:
                    return str(hit)
            return str(vals[0])
    return None


def _json_value(lit: Literal):
    """Literal -> JSON-safe value (numbers stay numbers, everything else becomes text)."""
    from decimal import Decimal
    v = lit.toPython()
    if isinstance(v, bool) or isinstance(v, (int, float)):
        return v
    if isinstance(v, Decimal):
        return float(v)
    return str(v)


def _is_builtin(uri) -> bool:
    return str(uri).startswith(BUILTIN_NS)


def _object_properties(g: rdflib.Graph) -> set[URIRef]:
    props = {p for t in OBJECT_PROPERTY_TYPES for p in g.subjects(RDF.type, t) if isinstance(p, URIRef)}
    datatype = set(g.subjects(RDF.type, OWL.DatatypeProperty))
    # FunctionalProperty etc. can also be datatype properties
    return {p for p in props if p not in datatype}


def _expand(g: rdflib.Graph, node) -> list[URIRef]:
    """A class expression -> named classes (unions/intersections flattened)."""
    if isinstance(node, URIRef):
        return [node]
    out = []
    for p in (OWL.unionOf, OWL.intersectionOf):
        for lst in g.objects(node, p):
            for item in Collection(g, lst):
                out.extend(_expand(g, item))
    return out


def build_model(graph: rdflib.Graph, load_log: list[str] | None = None) -> OntologyModel:
    m = OntologyModel(graph=graph, load_log=load_log or [])
    g = graph
    onto = next(iter(g.subjects(RDF.type, OWL.Ontology)), None)
    if onto is not None:
        m.title = _best_literal(g, onto, (URIRef("http://purl.org/dc/terms/title"),
                                          URIRef("http://purl.org/dc/elements/1.1/title"), RDFS.label)) or str(onto)

    declared = {c for t in (OWL.Class, RDFS.Class) for c in g.subjects(RDF.type, t) if isinstance(c, URIRef)}
    declared -= {OWL.Thing, OWL.Nothing}
    schemes = {s for s in g.subjects(RDF.type, SKOS.ConceptScheme) if isinstance(s, URIRef)}
    concepts = {c for c in g.subjects(RDF.type, SKOS.Concept) if isinstance(c, URIRef)}
    concepts |= {c for c in g.subjects(SKOS.inScheme, None) if isinstance(c, URIRef)} - schemes
    individuals = {i for i in g.subjects(RDF.type, OWL.NamedIndividual) if isinstance(i, URIRef)}
    for s, o in g.subject_objects(RDF.type):
        if isinstance(s, URIRef) and o in declared and s not in schemes and s not in concepts:
            individuals.add(s)

    def add(uri, kind: NodeKind):
        key = str(uri)
        if key in m.nodes or _is_builtin(uri):
            return
        m.nodes[key] = Node(key, m.label(uri), kind, m.prefix(uri), m.qname(uri), m.comment(uri))

    for c in declared:
        add(c, "class")
    for s in schemes:
        add(s, "scheme")
    for c in concepts:
        add(c, "concept")
    for i in individuals:
        add(i, "individual")

    def ensure_class(uri) -> bool:
        if not isinstance(uri, URIRef) or _is_builtin(uri):
            return False
        if str(uri) not in m.nodes:
            add(uri, "external")
        return True

    seen: set[tuple] = set()

    def edge(src, tgt, kind, label, predicate="", detail=""):
        key = (str(src), str(tgt), kind, label)
        if key in seen or str(src) == str(tgt) and kind not in ("object_property", "assertion"):
            return
        seen.add(key)
        m.edges.append(Edge(f"e{len(m.edges)}", str(src), str(tgt), kind, label, str(predicate), detail))

    # subclass + restrictions + equivalence
    for c, sup in g.subject_objects(RDFS.subClassOf):
        if not isinstance(c, URIRef) or _is_builtin(c):
            continue
        ensure_class(c)
        if isinstance(sup, URIRef):
            if ensure_class(sup):
                edge(c, sup, "subclass", "subClassOf", RDFS.subClassOf)
        else:
            _restriction(m, g, c, sup, ensure_class, edge)
    for c, eq in g.subject_objects(OWL.equivalentClass):
        if isinstance(c, URIRef) and isinstance(eq, URIRef):
            ensure_class(c)
            ensure_class(eq)
            edge(c, eq, "equivalent", "≡ equivalent", OWL.equivalentClass)
        elif isinstance(c, URIRef):
            _restriction(m, g, c, eq, ensure_class, edge, equivalent=True)
            for named in _expand(g, eq):
                if ensure_class(named):
                    edge(c, named, "equivalent", "≡ (part of definition)", OWL.equivalentClass)
    for a, b in g.subject_objects(OWL.disjointWith):
        if isinstance(a, URIRef) and isinstance(b, URIRef) and str(a) in m.nodes and str(b) in m.nodes:
            edge(a, b, "disjoint", "disjoint", OWL.disjointWith)

    # object properties
    obj_props = _object_properties(g)
    for p in obj_props:
        domains = [d for x in g.objects(p, RDFS.domain) for d in _expand(g, x)]
        ranges = [r for x in g.objects(p, RDFS.range) for r in _expand(g, x)]
        detail = m.comment(p)
        if not domains or not ranges:
            m.unattached_properties.append(str(p))
            continue
        for d in domains:
            for r in ranges:
                if ensure_class(d) and ensure_class(r):
                    edge(d, r, "object_property", m.label(p), p, detail)

    # datatype properties -> attributes on the domain class
    for p in set(g.subjects(RDF.type, OWL.DatatypeProperty)):
        if not isinstance(p, URIRef):
            continue
        attr = {"property": m.qname(p), "label": m.label(p),
                "range": ", ".join(m.qname(r) for r in g.objects(p, RDFS.range) if isinstance(r, URIRef)),
                "comment": m.comment(p)}
        for ap, val in g.predicate_objects(p):
            if ap in STRUCTURAL or ap in (RDFS.domain, RDFS.range):
                continue
            key = m.label(ap) if not _is_builtin(ap) else m.qname(ap)
            if isinstance(val, Literal):
                attr[key] = _json_value(val)
            elif isinstance(val, URIRef):
                attr[key] = m.qname(val)
                if str(val) in m.nodes and m.nodes[str(val)].kind == "scheme":
                    for d in [d for x in g.objects(p, RDFS.domain) for d in _expand(g, x)]:
                        if ensure_class(d):
                            edge(d, val, "codelist", f"{m.label(p)} codes", ap)
        domains = [d for x in g.objects(p, RDFS.domain) for d in _expand(g, x)]
        if not domains:
            m.unattached_properties.append(str(p))
        for d in domains:
            ensure_class(d)
            m.attributes[str(d)].append(attr)

    # SKOS / OWL mappings to external vocabularies
    for pred, name in MAPPING_PREDICATES.items():
        for a, b in g.subject_objects(pred):
            if isinstance(a, URIRef) and isinstance(b, URIRef) and str(a) in m.nodes:
                if str(b) not in m.nodes:
                    add(b, "external")
                edge(a, b, "mapping", name, pred)

    # individuals
    for i in individuals:
        for t in g.objects(i, RDF.type):
            if isinstance(t, URIRef) and str(t) in m.nodes and m.nodes[str(t)].kind in ("class", "external"):
                edge(i, t, "instance", "instance of", RDF.type)
        for p, o in g.predicate_objects(i):
            if p in obj_props and isinstance(o, URIRef) and str(o) in m.nodes:
                edge(i, o, "assertion", m.label(p), p)

    # SKOS structure
    for c in concepts:
        for s in g.objects(c, SKOS.inScheme):
            if str(s) in m.nodes and not any(True for _ in g.objects(c, SKOS.broader)):
                edge(c, s, "skos", "in scheme", SKOS.inScheme)
        for b in g.objects(c, SKOS.broader):
            if str(b) in m.nodes:
                edge(c, b, "skos", "broader", SKOS.broader)
        for s in g.objects(c, SKOS.topConceptOf):
            if str(s) in m.nodes:
                edge(c, s, "skos", "top concept of", SKOS.topConceptOf)
    for b, n in g.subject_objects(SKOS.narrower):
        if str(b) in m.nodes and str(n) in m.nodes:
            edge(n, b, "skos", "broader", SKOS.narrower)

    # anything else that links two displayed nodes
    handled = STRUCTURAL | obj_props
    for s, p, o in g:
        if p in handled or not isinstance(s, URIRef) or not isinstance(o, URIRef):
            continue
        if str(s) in m.nodes and str(o) in m.nodes and (str(s), str(o)) != ():
            edge(s, o, "other", m.label(p), p)
    return m


def _restriction(m, g, cls, node, ensure_class, edge, equivalent=False):
    if (node, RDF.type, OWL.Restriction) not in g:
        return
    prop = next(g.objects(node, OWL.onProperty), None)
    if prop is None:
        return
    plabel = m.label(prop)
    marks = [(OWL.someValuesFrom, "∃"), (OWL.allValuesFrom, "∀"), (OWL.hasValue, "=")]
    target, symbol = None, ""
    for pred, sym in marks:
        val = next(g.objects(node, pred), None)
        if val is not None:
            target, symbol = val, sym
            break
    card = ""
    for pred, fmt in ((OWL.qualifiedCardinality, "{v}"), (OWL.cardinality, "{v}"),
                      (OWL.minQualifiedCardinality, "≥{v}"), (OWL.minCardinality, "≥{v}"),
                      (OWL.maxQualifiedCardinality, "≤{v}"), (OWL.maxCardinality, "≤{v}")):
        val = next(g.objects(node, pred), None)
        if val is not None:
            card = fmt.format(v=val)
            break
    if target is None:
        target = next(g.objects(node, OWL.onClass), None) or next(g.objects(prop, RDFS.range), None)
    targets = _expand(g, target) if target is not None else []
    label = f"{symbol} {plabel}".strip() + (f" [{card}]" if card else "")
    if equivalent:
        label = "≡ " + label
    for t in targets:
        if ensure_class(t):
            edge(cls, t, "restriction", label, prop, "owl:Restriction")
