"""Right-hand details panel for a selected node or relation."""
from __future__ import annotations

from dash import html
from rdflib import Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from .model import EDGE_KINDS, NODE_KINDS, OntologyModel

PREFERRED_COLUMNS = ["source table", "source column", "semantic type", "sensitivity", "fill rate", "code list"]


def _sec(title: str, *children):
    return html.Div([html.H5(title), *children], className="d-sec")


def _items(values: list[str], empty: str | None = None):
    if not values:
        return html.Div(empty, className="muted") if empty else None
    return html.Ul([html.Li(v) for v in values])


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.0%}" if 0 <= v <= 1 else f"{v:,.2f}"
    return str(v)


def _attribute_table(rows: list[dict]):
    keys: list[str] = []
    for r in rows:
        for k in r:
            if k not in keys and k not in ("property", "label", "range", "comment"):
                keys.append(k)
    keys.sort(key=lambda k: (PREFERRED_COLUMNS.index(k) if k in PREFERRED_COLUMNS else 99, k))
    header = ["Attribute", "Range", *keys, "Description"]
    body = []
    for r in sorted(rows, key=lambda r: r["label"].lower()):
        cells = [html.Td([html.B(r["label"]), html.Div(r["property"], className="iri")]),
                 html.Td(r.get("range", ""))]
        cells += [html.Td(_fmt(r[k]) if k in r else "") for k in keys]
        cells.append(html.Td(r.get("comment", ""), className="wrap"))
        body.append(html.Tr(cells))
    return html.Div(html.Table([html.Thead(html.Tr([html.Th(h) for h in header])), html.Tbody(body)],
                               className="tbl"), className="tbl-wrap")


def _rel_lines(model: OntologyModel, nid: str, outgoing: bool, skip: tuple = ("subclass", "instance")) -> list[str]:
    lines = []
    for e in model.edges:
        if e.kind in skip:
            continue
        if outgoing and e.source == nid:
            lines.append(f"{e.label} → {model.nodes[e.target].label}")
        elif not outgoing and e.target == nid:
            lines.append(f"{model.nodes[e.source].label} → {e.label}")
    return sorted(set(lines), key=str.lower)


def _triples(model: OntologyModel, uri: URIRef):
    rows = []
    for p, o in sorted(model.graph.predicate_objects(uri), key=lambda po: (str(po[0]), str(po[1])))[:300]:
        obj = model.qname(o) if isinstance(o, URIRef) else (str(o) if isinstance(o, Literal) else "[blank node]")
        rows.append(html.Tr([html.Td(model.qname(p)), html.Td(obj, className="wrap")]))
    if not rows:
        return None
    return html.Details([html.Summary(f"All statements about this resource ({len(rows)})"),
                         html.Div(html.Table([html.Tbody(rows)], className="tbl"), className="tbl-wrap")],
                        className="d-sec")


def node_details(model: OntologyModel, nid: str):
    n = model.nodes.get(nid)
    if n is None:
        return placeholder()
    g, uri = model.graph, URIRef(nid)
    parts = [html.P(n.label, className="d-title"),
             html.Span(NODE_KINDS.get(n.kind, n.kind), className="badge"),
             html.Span(n.ns, className="badge"),
             html.Div(nid, className="iri")]
    if n.comment:
        parts.append(html.P(n.comment, style={"fontSize": "13px", "marginTop": "8px"}))
    parts.append(html.Button("Focus graph on this", id="focus-btn", className="btn primary",
                             style={"marginTop": "8px"}))

    if n.kind in ("class", "external"):
        supers = [model.nodes[e.target].label for e in model.edges if e.kind == "subclass" and e.source == nid]
        subs = [model.nodes[e.source].label for e in model.edges if e.kind == "subclass" and e.target == nid]
        parts += [_sec("Superclasses", _items(sorted(supers), "—")), _sec("Subclasses", _items(sorted(subs), "—"))]
        attrs = model.attributes.get(nid, [])
        if attrs:
            parts.append(_sec(f"Attributes ({len(attrs)})", _attribute_table(attrs)))
        out, inc = _rel_lines(model, nid, True), _rel_lines(model, nid, False)
        if out:
            parts.append(_sec("Relations from this class", _items(out)))
        if inc:
            parts.append(_sec("Relations to this class", _items(inc)))
        inst = [model.nodes[e.source].label for e in model.edges if e.kind == "instance" and e.target == nid]
        if inst:
            parts.append(_sec("Individuals", _items(sorted(inst))))
        if n.kind == "external":
            parts.append(_sec("Note", html.Div("Referenced here but not defined in the loaded file(s).",
                                               className="muted")))
    elif n.kind == "scheme":
        concepts = []
        for c in g.subjects(SKOS.inScheme, uri):
            notation = next((str(x) for x in g.objects(c, SKOS.notation)), "")
            concepts.append(f"{notation + ' — ' if notation else ''}{model.label(c)}")
        parts.append(_sec(f"Concepts ({len(concepts)})", _items(sorted(concepts), "—")))
        users = _rel_lines(model, nid, False, skip=("subclass", "instance", "skos"))
        if users:
            parts.append(_sec("Used by", _items(users)))
    elif n.kind == "concept":
        notation = ", ".join(str(x) for x in g.objects(uri, SKOS.notation))
        if notation:
            parts.append(_sec("Notation", html.Div(notation)))
        parts.append(_sec("Scheme", _items([model.label(s) for s in g.objects(uri, SKOS.inScheme)], "—")))
        parts.append(_sec("Broader", _items([model.label(b) for b in g.objects(uri, SKOS.broader)], "—")))
        alt = [str(a) for a in g.objects(uri, SKOS.altLabel)]
        if alt:
            parts.append(_sec("Alternative labels", _items(alt)))
    elif n.kind == "individual":
        types = [model.qname(t) for t in g.objects(uri, RDF.type) if t != OWL.NamedIndividual]
        parts.append(_sec("Types", _items(types, "—")))
        out = _rel_lines(model, nid, True)
        if out:
            parts.append(_sec("Relations", _items(out)))
        values = [f"{model.label(p)}: {o}" for p, o in g.predicate_objects(uri)
                  if isinstance(o, Literal) and p not in (RDFS.label, RDFS.comment)]
        if values:
            parts.append(_sec("Values", _items(sorted(values))))
    if (t := _triples(model, uri)) is not None:
        parts.append(t)
    return html.Div(parts)


def edge_details(model: OntologyModel, data: dict):
    g = model.graph
    src, tgt = model.nodes.get(data["source"]), model.nodes.get(data["target"])
    parts = [html.P(data.get("label") or EDGE_KINDS.get(data["kind"], ""), className="d-title"),
             html.Span(EDGE_KINDS.get(data["kind"], data["kind"]), className="badge"),
             html.Div([html.B(src.label if src else data["source"]), "  →  ",
                       html.B(tgt.label if tgt else data["target"])], style={"marginTop": "8px", "fontSize": "14px"})]
    pred = data.get("predicate")
    if pred:
        p = URIRef(pred)
        parts += [_sec("Property", html.Div(model.qname(p)), html.Div(pred, className="iri"))]
        if c := model.comment(p):
            parts.append(_sec("Description", html.Div(c, style={"fontSize": "13px"})))
        chars = sorted(model.qname(t).split(":")[-1] for t in g.objects(p, RDF.type)
                       if t not in (OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty))
        if chars:
            parts.append(_sec("Characteristics", _items(chars)))
        inv = [model.label(i) for i in g.objects(p, OWL.inverseOf)] + [model.label(i) for i in g.subjects(OWL.inverseOf, p)]
        if inv:
            parts.append(_sec("Inverse", _items(inv)))
        sup = [model.label(s) for s in g.objects(p, RDFS.subPropertyOf)]
        if sup:
            parts.append(_sec("Sub-property of", _items(sup)))
        if data["kind"] == "object_property":
            dom = [model.qname(d) for d in g.objects(p, RDFS.domain) if isinstance(d, URIRef)]
            rng = [model.qname(r) for r in g.objects(p, RDFS.range) if isinstance(r, URIRef)]
            parts.append(_sec("Declared domain / range", html.Div(f"{', '.join(dom) or '(class expression)'}  →  "
                                                                  f"{', '.join(rng) or '(class expression)'}",
                                                                  style={"fontSize": "13px"})))
    return html.Div(parts)


def placeholder():
    return html.Div([html.P("Details", className="d-title"),
                     html.P("Click a class, individual, concept or relation in the graph to see its definition, "
                            "attributes and links.", className="muted")])
