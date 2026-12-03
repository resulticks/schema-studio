"""Cytoscape stylesheet: shape by node kind, colour by namespace, line style by relation type."""
from __future__ import annotations

EDGE_STYLES = {
    #  kind:           (colour,   line,     arrow,      fill)
    "subclass":        ("#4B5563", "solid",  "triangle", "hollow"),
    "object_property": ("#2E6DB4", "solid",  "triangle", "filled"),
    "restriction":     ("#8E44AD", "dashed", "triangle", "filled"),
    "equivalent":      ("#2CA02C", "solid",  "none",     "filled"),
    "disjoint":        ("#D62728", "dotted", "none",     "filled"),
    "mapping":         ("#9E9E9E", "dotted", "vee",      "filled"),
    "instance":        ("#E67E22", "dashed", "triangle", "hollow"),
    "assertion":       ("#E67E22", "solid",  "triangle", "filled"),
    "skos":            ("#17A2B8", "solid",  "vee",      "filled"),
    "codelist":        ("#17A2B8", "dashed", "vee",      "filled"),
    "other":           ("#B0B7C3", "solid",  "vee",      "filled"),
}


def stylesheet(show_edge_labels: bool = True) -> list[dict]:
    sheet = [
        {"selector": "node", "style": {
            "label": "data(label)", "text-wrap": "wrap", "text-max-width": "160px", "font-size": "14px",
            "text-valign": "center", "text-halign": "center", "color": "#FFFFFF", "font-weight": 600,
            "background-color": "data(color)", "shape": "round-rectangle", "width": "label", "height": "label",
            "padding": "10px", "border-width": 1, "border-color": "#FFFFFF",
            "text-outline-width": 0}},
        {"selector": "node.external", "style": {
            "background-color": "#F3F4F6", "color": "#4B5563", "border-color": "#9E9E9E",
            "border-style": "dashed", "border-width": 1.5, "font-weight": 500}},
        {"selector": "node.individual", "style": {
            "shape": "diamond", "padding": "18px", "font-size": "12px", "text-max-width": "120px",
            "background-opacity": 0.85}},
        {"selector": "node.scheme", "style": {"shape": "hexagon", "padding": "14px", "background-color": "#17A2B8"}},
        {"selector": "node.concept", "style": {
            "shape": "ellipse", "font-size": "11px", "padding": "7px", "background-color": "#E8F7FA",
            "color": "#0E6674", "border-color": "#17A2B8", "border-width": 1, "font-weight": 500}},
        {"selector": "node.focus", "style": {"border-width": 4, "border-color": "#F5B700"}},
        {"selector": "node:selected", "style": {"border-width": 4, "border-color": "#111827"}},
        {"selector": "edge", "style": {
            "curve-style": "bezier", "width": 1.8, "arrow-scale": 1.2, "font-size": "11px",
            "text-rotation": "autorotate", "color": "#374151", "text-background-color": "#FFFFFF",
            "text-background-opacity": 0.9, "text-background-padding": "2px",
            "label": "data(label)" if show_edge_labels else ""}},
        {"selector": "edge:selected", "style": {"width": 3.5, "line-color": "#111827", "target-arrow-color": "#111827"}},
    ]
    for kind, (color, line, arrow, fill) in EDGE_STYLES.items():
        style = {"line-color": color, "line-style": line, "target-arrow-shape": arrow,
                 "target-arrow-color": color, "target-arrow-fill": fill}
        if kind == "subclass":
            style["label"] = ""          # the hollow arrow already says "is a"
        if kind in ("mapping", "other", "skos"):
            style["width"] = 1.1
        sheet.append({"selector": f"edge.{kind}", "style": style})
    return sheet


LAYOUTS = {
    "dagre": {"name": "dagre", "rankDir": "BT", "nodeSep": 25, "rankSep": 55, "edgeSep": 8, "ranker": "tight-tree",
              "animate": False, "fit": True, "padding": 30},
    "cola": {"name": "cola", "animate": False, "avoidOverlap": True, "nodeSpacing": 18, "edgeLength": 130,
             "maxSimulationTime": 3000, "nodeDimensionsIncludeLabels": True, "fit": True, "padding": 30},
    "cose": {"name": "cose", "animate": False, "idealEdgeLength": 120, "nodeRepulsion": 12000,
             "nodeOverlap": 40, "nodeDimensionsIncludeLabels": True, "gravity": 0.25, "numIter": 1500,
             "fit": True, "padding": 30},
    "breadthfirst": {"name": "breadthfirst", "directed": True, "spacingFactor": 1.15, "animate": False, "padding": 30},
    "concentric": {"name": "concentric", "minNodeSpacing": 30, "animate": False, "padding": 30},
    "circle": {"name": "circle", "animate": False, "padding": 30},
    "grid": {"name": "grid", "animate": False, "padding": 30},
}
LAYOUT_LABELS = {"dagre": "Hierarchy (superclasses on top)", "cola": "Force-directed (no overlaps)",
                 "cose": "Force-directed (fast, large graphs)",
                 "breadthfirst": "Tree (breadth-first)", "concentric": "Concentric", "circle": "Circle", "grid": "Grid"}
