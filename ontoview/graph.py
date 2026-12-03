"""Filtering, neighbourhood focus and conversion to Cytoscape elements."""
from __future__ import annotations

from collections import deque

from .model import OntologyModel

PALETTE = ["#1F77B4", "#2CA02C", "#9467BD", "#D62728", "#FF7F0E", "#17BECF", "#8C564B", "#E377C2",
           "#BCBD22", "#393B79", "#637939", "#843C39", "#7B4173", "#3182BD", "#31A354"]
EXTERNAL_COLOR = "#9E9E9E"


def namespace_colors(model: OntologyModel) -> dict[str, str]:
    colors = {}
    i = 0
    for ns, _ in model.namespaces():
        if all(n.kind == "external" for n in model.nodes.values() if n.ns == ns):
            colors[ns] = EXTERNAL_COLOR
        else:
            colors[ns] = PALETTE[i % len(PALETTE)]
            i += 1
    return colors


def neighbourhood(model: OntologyModel, centre: str, depth: int, edge_kinds: set[str]) -> set[str]:
    adj: dict[str, set[str]] = {}
    for e in model.edges:
        if e.kind in edge_kinds:
            adj.setdefault(e.source, set()).add(e.target)
            adj.setdefault(e.target, set()).add(e.source)
    keep, q = {centre}, deque([(centre, 0)])
    while q:
        node, d = q.popleft()
        if d >= depth:
            continue
        for nb in adj.get(node, ()):
            if nb not in keep:
                keep.add(nb)
                q.append((nb, d + 1))
    return keep


def elements(model: OntologyModel, *, namespaces: set[str] | None, node_kinds: set[str], edge_kinds: set[str],
             focus: str | None = None, depth: int = 1, hide_isolated: bool = False,
             colors: dict[str, str] | None = None) -> tuple[list[dict], dict[str, int]]:
    colors = colors or namespace_colors(model)
    visible = {nid for nid, n in model.nodes.items()
               if n.kind in node_kinds and (namespaces is None or n.ns in namespaces)}
    if focus and focus in model.nodes:
        visible = (visible | {focus}) & neighbourhood(model, focus, depth, edge_kinds) | {focus}
    edges = [e for e in model.edges if e.kind in edge_kinds and e.source in visible and e.target in visible]
    if hide_isolated:
        linked = {e.source for e in edges} | {e.target for e in edges}
        visible = {n for n in visible if n in linked or n == focus}

    out: list[dict] = []
    for nid in sorted(visible, key=lambda n: model.nodes[n].label.lower()):
        n = model.nodes[nid]
        n_attrs = len(model.attributes.get(nid, []))
        classes = [n.kind] + (["focus"] if nid == focus else [])
        out.append({"data": {"id": nid, "label": n.label + (f"\n({n_attrs} attributes)" if n_attrs else ""),
                             "name": n.label, "kind": n.kind, "ns": n.ns, "qname": n.qname,
                             "color": EXTERNAL_COLOR if n.kind == "external" else colors.get(n.ns, PALETTE[0])},
                    "classes": " ".join(classes)})
    for e in edges:
        out.append({"data": {"id": e.id, "source": e.source, "target": e.target, "label": e.label,
                             "kind": e.kind, "predicate": e.predicate}, "classes": e.kind})
    return out, {"nodes": len(visible), "edges": len(edges)}
