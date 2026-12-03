"""OntoView: a Dash frontend that reads ontology files and shows their relations as an interactive graph."""
from __future__ import annotations

import base64
import logging
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs

import dash_cytoscape as cyto
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update

from . import __version__
from .details import edge_details, node_details, placeholder
from .graph import elements, namespace_colors
from .loader import SUPPORTED, OntologyLoadError, load, load_paths
from .model import EDGE_KINDS, NODE_KINDS, OntologyModel, build_model
from .styles import EDGE_STYLES, LAYOUT_LABELS, LAYOUTS, stylesheet

cyto.load_extra_layouts()          # bundled dagre/cola/klay; works offline
log = logging.getLogger("ontoview")

FAST_LAYOUT_LIMIT = 300    # above this many nodes, expensive layouts are swapped for a fast one
RENDER_LIMIT = 400         # above this, start focused on the most connected node unless "Draw all" is on
SLOW_LAYOUTS = {"dagre", "cola", "cose"}
DEFAULT_EDGE_KINDS = [k for k in EDGE_KINDS if k not in ("other",)]
DEFAULT_NODE_KINDS = ["class", "external", "individual", "scheme"]


class ModelCache:
    """Parsed ontologies kept in server memory (keyed by a token in the browser), bounded LRU."""

    def __init__(self, size: int = 8):
        self.size, self.items = size, OrderedDict()

    def put(self, model: OntologyModel) -> str:
        key = uuid.uuid4().hex
        self.items[key] = model
        while len(self.items) > self.size:
            self.items.popitem(last=False)
        return key

    def get(self, key: str | None) -> OntologyModel | None:
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key]
        return None


CACHE = ModelCache()


def _section(title: str, *children):
    return html.Div([html.H4(title), *children], className="section")


def _legend():
    rows = []
    for kind, (color, line, _arrow, _fill) in EDGE_STYLES.items():
        rows.append(html.Div([html.I(style={"borderTop": f"2px {line} {color}"}), EDGE_KINDS[kind]]))
    return html.Details([html.Summary("Legend"), *rows], className="legend")


def _hub(model: OntologyModel, edge_kinds: set[str]) -> str | None:
    degree: dict[str, int] = {}
    for e in model.edges:
        if e.kind in edge_kinds:
            degree[e.source] = degree.get(e.source, 0) + 1
            degree[e.target] = degree.get(e.target, 0) + 1
    return max(degree, key=lambda n: (degree[n], model.nodes[n].kind == "class")) if degree else None


Resolver = Callable[[dict[str, str]], "tuple[list[Path], str | None] | None"]


def create_app(initial: OntologyModel | None = None, file_dir: Path | None = None, *,
               url_base: str = "/", resolver: Resolver | None = None, server=True,
               back_link: tuple[str, str] | None = None, title: str = "OntoView") -> Dash:
    """url_base: path the browser reaches the app under (e.g. "/ontoview/" when mounted in Schema Studio, which
    strips that prefix before the request reaches Flask, so routes stay at "/").
    resolver: maps the page's query string to ontology files to open on load, e.g. ?project=..&run=..
    back_link: (label, href) shown in the header, e.g. back to the Studio project."""
    app = Dash(__name__, title=title, assets_folder=str(Path(__file__).parent / "assets"),
               suppress_callback_exceptions=True, requests_pathname_prefix=url_base,
               routes_pathname_prefix="/", server=server)
    initial_key = CACHE.put(initial) if initial else None
    files = sorted(p.name for p in file_dir.iterdir() if p.suffix.lower() in SUPPORTED) if file_dir else []

    sidebar = html.Div(className="sidebar", children=[
        _section("Ontology", dcc.Upload(id="upload", multiple=True, className="upload",
                                        children=html.Div(["Drop ontology files here or ", html.B("browse"),
                                                           html.Div(" ".join(SUPPORTED), className="muted")])),
                 *([dcc.Dropdown(id="file-pick", options=files, multi=True, placeholder="…or open from folder",
                                 style={"marginTop": "8px", "fontSize": "13px"})] if files else
                   [dcc.Dropdown(id="file-pick", style={"display": "none"})]),
                 html.Div(id="load-msg")),
        _section("Contents", html.Div(id="stats")),
        _section("Find & focus",
                 dcc.Dropdown(id="search", placeholder="Search classes, concepts…", style={"fontSize": "13px"}),
                 html.Div([html.Span("Neighbourhood depth", className="muted"),
                           dcc.Slider(id="depth", min=1, max=4, step=1, value=1,
                                      marks={i: str(i) for i in range(1, 5)})], style={"marginTop": "8px"}),
                 html.Button("Show whole ontology", id="clear-focus", className="btn")),
        _section("Layout", dcc.Dropdown(id="layout", value="dagre", clearable=False, style={"fontSize": "13px"},
                                        options=[{"label": v, "value": k} for k, v in LAYOUT_LABELS.items()]),
                 html.Div(className="row", style={"marginTop": "8px"}, children=[
                     dcc.Checklist(id="toggles", className="checks", value=["labels"],
                                   options=[{"label": "Relation labels", "value": "labels"},
                                            {"label": "Hide unconnected", "value": "hide_isolated"},
                                            {"label": "Draw all, even if large", "value": "all"}])])),
        _section("Namespaces", dcc.Checklist(id="namespaces", className="checks")),
        _section("Show nodes", dcc.Checklist(id="node-kinds", className="checks", value=DEFAULT_NODE_KINDS,
                                             options=[{"label": v, "value": k} for k, v in NODE_KINDS.items()])),
        _section("Show relations", dcc.Checklist(
            id="edge-kinds", className="checks", value=DEFAULT_EDGE_KINDS,
            options=[{"label": html.Span([html.Span(className="swatch", style={"background": EDGE_STYLES[k][0]}), v]),
                      "value": k} for k, v in EDGE_KINDS.items()])),
        _section("Export", html.Div(className="row", children=[
            html.Button("PNG", id="png", className="btn"), html.Button("SVG", id="svg", className="btn")])),
        html.Div(f"OntoView {__version__}", className="muted"),
    ])

    canvas = html.Div(className="canvas", children=[
        cyto.Cytoscape(id="graph", elements=[], layout=LAYOUTS["dagre"], stylesheet=stylesheet(True),
                       style={"width": "100%", "height": "100%"}, minZoom=0.05, maxZoom=1.4,
                       boxSelectionEnabled=False, responsive=True),
        html.Div(id="empty", className="empty"),
        html.Div(id="info", className="info"),
        _legend(),
    ])

    link = back_link
    app.layout = html.Div(className="app", children=[
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="model-key", data=initial_key),
        dcc.Store(id="selected"),
        html.Div(className="header", children=[
            html.Span("OntoView", className="brand"), html.Span(id="onto-title", className="title"),
            html.A(link[0] if link else "Back to project", id="back", href=link[1] if link else "#", className="back",
                   style=None if link else {"display": "none"})]),
        sidebar, canvas,
        html.Div(id="details", className="details", children=placeholder()),
    ])

    if resolver is not None:
        @app.callback(Output("model-key", "data", allow_duplicate=True),
                      Output("load-msg", "children", allow_duplicate=True),
                      Output("back", "href"), Output("back", "style"),
                      Input("url", "search"), prevent_initial_call="initial_duplicate")
        def open_from_url(search):
            """Open the ontology the page URL names, e.g. ?project=<id>&run=<id> inside Schema Studio."""
            args = {k: v[-1] for k, v in parse_qs((search or "").lstrip("?")).items()}
            if not args:
                return no_update, no_update, no_update, no_update
            try:
                found = resolver(args)
            except Exception as exc:  # noqa: BLE001 - shown in the page
                return no_update, html.Div(f"Could not open: {exc}", className="error"), no_update, no_update
            if not found:
                return no_update, html.Div("That ontology is not available.", className="error"), no_update, no_update
            paths, back = found
            try:
                graph, msgs = load_paths(paths)
            except (OntologyLoadError, OSError) as exc:
                return no_update, html.Div(str(exc), className="error"), no_update, no_update
            key = CACHE.put(build_model(graph, msgs))
            return (key, html.Div([html.Div(m) for m in msgs], className="log"),
                    back or "#", None if back else {"display": "none"})

    # ------------------------------------------------------------------ loading
    @app.callback(Output("model-key", "data"), Output("load-msg", "children"),
                  Input("upload", "contents"), Input("file-pick", "value"),
                  State("upload", "filename"), prevent_initial_call=True)
    def load_files(contents, picked, filenames):
        try:
            if ctx.triggered_id == "upload" and contents:
                sources = [(name, base64.b64decode(c.split(",", 1)[1])) for name, c in zip(filenames, contents)]
                graph, msgs = load(sources)
            elif ctx.triggered_id == "file-pick" and picked and file_dir:
                paths = [(file_dir / name).resolve() for name in picked]
                if any(p.parent != file_dir.resolve() or not p.is_file() for p in paths):
                    return no_update, html.Div("File not available", className="error")
                graph, msgs = load_paths(paths)
            else:
                return no_update, no_update
            model = build_model(graph, msgs)
        except OntologyLoadError as exc:
            return no_update, html.Div(str(exc), className="error")
        return CACHE.put(model), html.Div([html.Div(m) for m in msgs], className="log")

    @app.callback(Output("onto-title", "children"), Output("stats", "children"),
                  Output("namespaces", "options"), Output("namespaces", "value"),
                  Output("search", "options"), Output("search", "value"),
                  Output("details", "children"), Input("model-key", "data"))
    def on_model(key):
        model = CACHE.get(key)
        if model is None:
            return "", html.Div("No ontology loaded.", className="muted"), [], [], [], None, placeholder()
        colors = namespace_colors(model)
        ns_opts = [{"label": html.Span([html.Span(className="swatch", style={"background": colors[ns]}),
                                        f"{ns} ({count})"]), "value": ns} for ns, count in model.namespaces()]
        stats = html.Table([html.Tr([html.Td(k.capitalize()), html.Td(f"{v:,}")])
                            for k, v in model.stats().items() if v], className="stats")
        search = sorted(({"label": f"{n.label}  ·  {n.qname}", "value": n.id} for n in model.nodes.values()),
                        key=lambda o: o["label"].lower())
        return (model.title, stats, ns_opts, [ns for ns, _ in model.namespaces()], search, None, placeholder())

    # ------------------------------------------------------------------ graph
    @app.callback(Output("graph", "elements"), Output("graph", "layout"), Output("info", "children"),
                  Output("empty", "children"), Output("empty", "style"),
                  Input("model-key", "data"), Input("namespaces", "value"), Input("node-kinds", "value"),
                  Input("edge-kinds", "value"), Input("search", "value"), Input("depth", "value"),
                  Input("toggles", "value"), Input("layout", "value"))
    def render(key, namespaces, node_kinds, edge_kinds, focus, depth, toggles, layout_name):
        layout = dict(LAYOUTS.get(layout_name, LAYOUTS["dagre"]))
        model = CACHE.get(key)
        if model is None:
            return ([], layout, "", "Load an ontology file (Turtle, OWL/RDF-XML, JSON-LD, N-Triples…) "
                    "to see its graph.", {})
        opts = dict(namespaces=set(namespaces or []), node_kinds=set(node_kinds or []),
                    edge_kinds=set(edge_kinds or []), depth=depth or 1,
                    hide_isolated="hide_isolated" in (toggles or []), colors=namespace_colors(model))
        els, counts = elements(model, focus=focus, **opts)
        counts_all = counts["nodes"]
        notes = []
        if counts["nodes"] > RENDER_LIMIT and not focus and "all" not in (toggles or []):
            hub = _hub(model, opts["edge_kinds"])
            if hub:
                focus = hub
                els, counts = elements(model, focus=hub, **opts)
                notes.append(f"{counts_all:,} nodes is too many to read at once, so this shows the most connected "
                             f"class and its neighbours. Use Find & focus to explore, or tick “Draw all”.")
        if counts["nodes"] > FAST_LAYOUT_LIMIT and layout_name in SLOW_LAYOUTS:
            layout = dict(LAYOUTS["breadthfirst"])
            notes.append(f"{LAYOUT_LABELS[layout_name]} is slow above {FAST_LAYOUT_LIMIT} nodes, so the tree "
                         "layout is used. Narrow the view with Find & focus or the filters to switch back.")
        layout["_refresh"] = uuid.uuid4().hex      # re-run the layout whenever elements change
        text = f"{counts['nodes']:,} nodes · {counts['edges']:,} relations"
        if focus and focus in model.nodes:
            text += f" · focused on {model.nodes[focus].label} (depth {depth})"
        info = [text] + [html.Div(n, className="warn") for n in notes]
        empty = "Nothing matches the current filters." if not counts["nodes"] else ""
        return els, layout, info, empty, {"display": "flex" if empty else "none"}

    @app.callback(Output("graph", "stylesheet"), Input("toggles", "value"))
    def restyle(toggles):
        return stylesheet("labels" in (toggles or []))

    # ------------------------------------------------------------------ selection & focus
    @app.callback(Output("details", "children", allow_duplicate=True), Output("selected", "data"),
                  Input("graph", "tapNodeData"), Input("graph", "tapEdgeData"), State("model-key", "data"),
                  prevent_initial_call=True)
    def select(node, edge, key):
        model = CACHE.get(key)
        if model is None:
            return placeholder(), None
        if ctx.triggered_id == "graph" and "tapEdgeData" in ctx.triggered[0]["prop_id"] and edge:
            return edge_details(model, edge), None
        if node:
            return node_details(model, node["id"]), node["id"]
        return placeholder(), None

    @app.callback(Output("search", "value", allow_duplicate=True),
                  Input("focus-btn", "n_clicks"), State("selected", "data"), prevent_initial_call=True)
    def focus_selected(n, selected):
        return selected if n and selected else no_update

    @app.callback(Output("search", "value", allow_duplicate=True), Input("clear-focus", "n_clicks"),
                  prevent_initial_call=True)
    def clear_focus(_n):
        return None

    @app.callback(Output("details", "children", allow_duplicate=True), Input("search", "value"),
                  State("model-key", "data"), prevent_initial_call=True)
    def show_focus(focus, key):
        model = CACHE.get(key)
        return node_details(model, focus) if model and focus else no_update

    # ------------------------------------------------------------------ export
    @app.callback(Output("graph", "generateImage"), Input("png", "n_clicks"), Input("svg", "n_clicks"),
                  prevent_initial_call=True)
    def export(_png, _svg):
        fmt = "svg" if ctx.triggered_id == "svg" else "png"
        return {"type": fmt, "action": "download", "filename": "ontology_graph", "options": {"full": True, "scale": 2}}

    return app
