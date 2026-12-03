from dash.development.base_component import Component

from ontoview.details import edge_details, node_details
from ontoview.graph import elements, neighbourhood
from ontoview.model import EDGE_KINDS, NODE_KINDS

ALL_N, ALL_E = set(NODE_KINDS), set(EDGE_KINDS)


def _ids(els):
    return {e["data"]["id"] for e in els if "source" not in e["data"]}


def test_all_elements_consistent(model):
    els, counts = elements(model, namespaces=None, node_kinds=ALL_N, edge_kinds=ALL_E)
    nodes = _ids(els)
    assert counts == {"nodes": 40, "edges": 55}
    for e in els:
        if "source" in e["data"]:
            assert e["data"]["source"] in nodes and e["data"]["target"] in nodes


def test_namespace_and_kind_filters(model):
    els, c = elements(model, namespaces={"hc"}, node_kinds={"class"}, edge_kinds={"subclass"})
    assert all(model.nodes[n].ns == "hc" and model.nodes[n].kind == "class" for n in _ids(els))
    assert c["edges"] == sum(1 for e in els if "source" in e["data"])
    els2, c2 = elements(model, namespaces={"hc"}, node_kinds={"class"}, edge_kinds={"subclass"}, hide_isolated=True)
    assert c2["nodes"] < c["nodes"]


def test_focus_depth(model, uri):
    p = uri("hc:Patient")
    one = neighbourhood(model, p, 1, ALL_E)
    two = neighbourhood(model, p, 2, ALL_E)
    assert p in one and uri("cdp:Customer") in one and uri("hc:Encounter") in one
    assert one < two and uri("hc:Facility") in two
    els, _ = elements(model, namespaces=None, node_kinds=ALL_N, edge_kinds=ALL_E, focus=p, depth=1)
    assert _ids(els) == one & {n for n in model.nodes if model.nodes[n].kind in ALL_N}
    assert any("focus" in e.get("classes", "") for e in els)


def test_details_render_for_every_node_and_edge(model):
    for nid in model.nodes:
        assert isinstance(node_details(model, nid), Component)
    for e in model.edges:
        data = {"source": e.source, "target": e.target, "label": e.label, "kind": e.kind, "predicate": e.predicate}
        assert isinstance(edge_details(model, data), Component)


def test_app_builds():
    from ontoview.app import create_app
    app = create_app(model := None)
    assert app.layout is not None and model is None
