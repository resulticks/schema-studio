"""Editable ER diagram in PowerPoint.

Every table is a native group (header + body rectangles) and every relationship is a
connector glued to the shapes, so moving a table in PowerPoint drags its lines along.
Slides: title, overview (all tables, names only), then detail pages with columns.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from math import floor
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from .layout import build_graph, column_pages, components, paginate
from ..models import SOURCE_LABELS, DatabaseSchema, Namespace, Table

NAVY = RGBColor(0x1F, 0x38, 0x64)
TEAL = RGBColor(0x1B, 0x6B, 0x73)
INK = RGBColor(0x22, 0x22, 0x22)
GREY = RGBColor(0x7F, 0x7F, 0x7F)
LIGHT = RGBColor(0xC9, 0xD3, 0xE6)
GOLD = RGBColor(0xB8, 0x86, 0x0B)
BLUE = RGBColor(0x2E, 0x75, 0xB6)
LINE = RGBColor(0x59, 0x6E, 0x8F)
ASSOC = RGBColor(0x7B, 0x4F, 0x9D)     # many-to-many associations (CRM)
PALE = RGBColor(0xEE, 0xF2, 0xF8)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

SLIDE_W, SLIDE_H = 13.333, 7.5
MARGIN_X, TOP, BOTTOM = 0.45, 1.15, 6.95
BOX_W, GAP_X, GAP_Y = 2.0, 0.58, 0.32
HEADER_H, LINE_H, PAD = 0.46, 0.155, 0.07
OV_W, OV_H, OV_GX, OV_GY = 1.62, 0.36, 0.22, 0.42
BLOCK_GAP = 0.55

# rectangle connection sites: 0 top, 1 left, 2 bottom, 3 right
TOP_PT, LEFT_PT, BOTTOM_PT, RIGHT_PT = 0, 1, 2, 3


def _trunc(text: str, n: int) -> str:
    text = text or ""
    return text if len(text) <= n else text[: max(n - 1, 1)] + "…"


@dataclass
class Box:
    ns: Namespace
    table: Table
    x: float = 0
    y: float = 0
    h: float = 0
    page: int = 0
    lines: list = field(default_factory=list)
    header_shape: object = None
    body_shape: object = None


def _column_positions(columns: list[list[int]], heights: dict[int, float]) -> dict[int, tuple[float, float]]:
    """Detail slides: columns centred across the slide, boxes stacked from the top."""
    width = len(columns) * BOX_W + (len(columns) - 1) * GAP_X
    x = (SLIDE_W - width) / 2
    out = {}
    for col in columns:
        y = TOP
        for t in col:
            out[t] = (x, y)
            y += heights[t] + GAP_Y
        x += BOX_W + GAP_X
    return out


def _cols(box_w: float, gap_x: float) -> int:
    return max(1, floor((SLIDE_W - 2 * MARGIN_X + gap_x) / (box_w + gap_x)))


def _positions(rows: list[list[int]], heights: dict[int, float], box_w: float, gap_x: float,
               gap_y: float) -> dict[int, tuple[float, float]]:
    """Centre each row; an empty row is a gap between unrelated groups."""
    out, y = {}, TOP
    for row in rows:
        if not row:
            y += BLOCK_GAP - gap_y
            continue
        width = len(row) * box_w + (len(row) - 1) * gap_x
        x = (SLIDE_W - width) / 2
        for t in row:
            out[t] = (x, y)
            x += box_w + gap_x
        y += max(heights[t] for t in row) + gap_y
    return out


def _column_lines(t: Table, max_cols: int) -> list[tuple[str, str, str]]:
    fk_cols = {c: fk.referred_table for fk in t.foreign_keys for c in fk.columns}
    pk = [c for c in t.columns if c.name in t.primary_key]
    fks = [c for c in t.columns if c.name in fk_cols and c.name not in t.primary_key]
    rest = [c for c in t.columns if c not in pk and c not in fks]
    ordered = pk + fks + rest
    shown = ordered if len(ordered) <= max_cols else ordered[: max_cols - 1]
    lines = []
    for c in shown:
        marker = "PK" if c.name in t.primary_key else ("FK" if c.name in fk_cols else "")
        if c.name in t.primary_key and c.name in fk_cols:
            marker = "PF"
        if c.name in fk_cols and c.name not in t.primary_key:
            dtype = "→ " + _trunc(fk_cols[c.name], 15)        # where an FK points beats its type
        else:
            dtype = _trunc(c.data_type.lower() if c.data_type.isupper() else c.data_type, 13)
        name = _trunc(c.name, max(12, 31 - len(dtype)))
        lines.append((marker, name, dtype))
    if len(ordered) > len(shown):
        lines.append(("", f"… {len(ordered) - len(shown)} more columns", ""))
    if not lines:
        lines.append(("", "(no columns)", ""))
    return lines


def _text(shape, paras: list[list[tuple[str, float, RGBColor, bool]]], align=PP_ALIGN.LEFT,
          anchor=MSO_ANCHOR.TOP, margin=0.06) -> None:
    tf = shape.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(margin)
    tf.margin_top = tf.margin_bottom = Inches(0.03)
    for i, runs in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(0)
        p.space_before = Pt(0)
        for text, size, color, bold in runs:
            r = p.add_run()
            r.text = text
            r.font.size = Pt(size)
            r.font.color.rgb = color
            r.font.bold = bold


def _rect(shapes, x, y, w, h, fill: RGBColor | None, line: RGBColor | None, line_w=0.75):
    s = shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(line_w)
    s.shadow.inherit = False
    return s


def _textbox(slide, x, y, w, h, paras, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    _text(tb, paras, align, anchor, margin=0)
    return tb


def _send_to_back(slide, shape) -> None:
    tree = slide.shapes._spTree
    tree.remove(shape._element)
    tree.insert(2, shape._element)


def _stacked(child_hdr, child, parent_hdr, parent) -> bool:
    """True when the boxes are in different rows (vertical routing reads better)."""
    child_bottom = child.top + child.height
    parent_bottom = parent.top + parent.height
    return child_bottom < parent_hdr.top or parent_bottom < child_hdr.top


def _connect(slide, child, child_hdr, parent, parent_hdr, inferred: bool, label: str,
             prefer_sides: bool = False, association: bool = False):
    """Elbow connector glued from the child table to the parent table, arrow at the parent.
    Associations (many-to-many, no key column) are dotted purple lines with no arrow."""
    cx = child.left + child.width / 2
    px = parent.left + parent.width / 2
    child_top, parent_top = child_hdr.top, parent_hdr.top
    same_row = abs(parent_top - child_top) < Inches(0.05)
    sideways = abs(px - cx) > child.width * 0.6
    if same_row or sideways and (prefer_sides or not _stacked(child_hdr, child, parent_hdr, parent)):
        a, ai, b, bi = (child, RIGHT_PT, parent, LEFT_PT) if px > cx else (child, LEFT_PT, parent, RIGHT_PT)
        if same_row:   # side by side: attach at header height for a clean straight line
            a = child_hdr if a is child else a
            b = parent_hdr if b is parent else b
    elif parent_top > child_top:
        a, ai, b, bi = child, BOTTOM_PT, parent_hdr, TOP_PT
    else:
        a, ai, b, bi = child_hdr, TOP_PT, parent, BOTTOM_PT
    kind = MSO_CONNECTOR.STRAIGHT if same_row else MSO_CONNECTOR.ELBOW
    conn = slide.shapes.add_connector(kind, 0, 0, 0, 0)
    conn.begin_connect(a, ai)
    conn.end_connect(b, bi)
    conn.line.color.rgb = ASSOC if association else LINE
    conn.line.width = Pt(1.0)
    if association:
        conn.line.dash_style = MSO_LINE_DASH_STYLE.ROUND_DOT
    elif inferred:
        conn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if not association:
        ln = conn.line._get_or_add_ln()
        ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    conn.name = label
    _send_to_back(slide, conn)
    return conn


def _note(ns: Namespace, t: Table) -> str:
    labels = ", ".join(([t.classification] if t.classification else []) + list(t.tags))
    text = f"{t.name} — {t.business_name}: {t.description or ''}"
    if ns.source:
        text = f"[{ns.source}] " + text
    if labels:
        text += f" [{labels}]"
    if t.relationships:
        text += " Associated with: " + "; ".join(
            r.target_table + (f" ({', '.join(x for x in r.labels if x != 'Unlabelled')})"
                              if any(x != "Unlabelled" for x in r.labels) else "") for r in t.relationships) + "."
    return text


class ERDiagramBuilder:
    def __init__(self, schema: DatabaseSchema, max_columns: int = 14, title: str | None = None,
                 author: str | None = None):
        self.schema = schema
        self.max_columns = max_columns
        self.title = title or f"{schema.database or 'Database'} — Entity-Relationship Diagram"
        self.author = author
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(SLIDE_W), Inches(SLIDE_H)
        self.blank = self.prs.slide_layouts[6]
        self.date = datetime.now(timezone.utc).strftime("%d %b %Y")
        self.has_assoc = any(t.relationships for _, t in schema.all_tables())

    def _source_text(self, namespaces) -> str:
        """'hospital (SQLite), sfdc (Salesforce)' for the sources on a page; '' for single-source schemas."""
        if not self.schema.is_multi_source():
            return ""
        out = []
        for ns in namespaces:
            if ns.source and ns.source not in [x.split(" (")[0] for x in out]:
                st = (self.schema.source_type_of(ns) or "").lower()
                out.append(f"{ns.source} ({SOURCE_LABELS.get(st, st)})" if st else ns.source)
        return ", ".join(out)

    # ------------------------------------------------------------------ helpers
    def _slide(self, title: str, subtitle: str | None = None):
        slide = self.prs.slides.add_slide(self.blank)
        _textbox(slide, MARGIN_X, 0.3, SLIDE_W - 2 * MARGIN_X, 0.5, [[(title, 22, NAVY, True)]])
        if subtitle:
            _textbox(slide, MARGIN_X, 0.75, SLIDE_W - 2 * MARGIN_X, 0.3, [[(subtitle, 11, GREY, False)]])
        return slide

    def _footer(self, slide, number: int, total: int, legend: bool) -> None:
        text = "  ·  ".join(x for x in (self.schema.database, f"generated {self.date}") if x)
        _textbox(slide, MARGIN_X, 7.12, 6.5, 0.25, [[(text, 8, GREY, False)]])
        _textbox(slide, SLIDE_W - MARGIN_X - 1.2, 7.12, 1.2, 0.25, [[(f"{number} / {total}", 8, GREY, False)]],
                 align=PP_ALIGN.RIGHT)
        if legend:
            runs = [("Solid ", 8, GREY, True), ("declared FK   ", 8, GREY, False),
                    ("Dashed ", 8, GREY, True), ("inferred FK   ", 8, GREY, False)]
            if self.has_assoc:
                runs += [("Dotted ", 8, ASSOC, True), ("association   ", 8, GREY, False)]
            runs += [("Arrow ", 8, GREY, True), ("points to the referenced table", 8, GREY, False)]
            _textbox(slide, 4.2, 7.12, 6.6, 0.25, [runs], align=PP_ALIGN.RIGHT)

    # ------------------------------------------------------------------ slides
    def _title_slide(self) -> None:
        s = self.prs.slides.add_slide(self.blank)
        band = _rect(s.shapes, 0, 0, SLIDE_W, 0.18, NAVY, None)
        band.name = "Accent band"
        summary = self.schema.summary()
        _textbox(s, 0.9, 2.2, 11.5, 1.2, [[(self.title, 34, NAVY, True)]])
        lines = [[(f"{summary['tables']} tables  ·  {summary['columns']} columns  ·  "
                   f"{summary['foreign_keys_declared']} declared and {summary['foreign_keys_inferred']} "
                   f"inferred relationships"
                   + (f"  ·  {summary['associations']} associations" if summary.get("associations") else ""),
                   16, INK, False)]]
        if srcs := self._source_text(self.schema.namespaces):
            lines.append([(f"Sources: {srcs}", 14, GREY, False)])
        doc = self.schema.documentation
        if doc.get("domain_hint"):
            lines.append([(f"Domain: {doc['domain_hint']}", 14, GREY, False)])
        lines.append([(self.date, 14, GREY, False)])
        if self.author:
            lines.append([(f"Prepared by {self.author}", 14, GREY, False)])
        _textbox(s, 0.9, 3.55, 11.5, 1.6, lines)
        _textbox(s, 0.9, 6.3, 11.5, 0.6, [[(
            "Fully editable: every table is a native PowerPoint group and every relationship a connector glued to it, "
            "so drag a table and its lines follow. Double-click any text to edit it, Ungroup a table to restyle it, "
            "and copy tables between slides. Table descriptions are in each slide's speaker notes.", 11, GREY, False)]])

    def _overview(self, graph, comps, tables) -> int:
        if len(tables) > 210:
            return 0
        heights = {t: OV_H for t in tables}
        pages = paginate(graph, comps, heights, _cols(OV_W, OV_GX), BOTTOM - TOP, OV_GY, BLOCK_GAP, True)
        for p, rows in enumerate(pages):
            suffix = f" ({p + 1} of {len(pages)})" if len(pages) > 1 else ""
            page_ns = [tables[t][0] for row in rows for t in row]
            srcs = self._source_text(page_ns)
            slide = self._slide(f"Overview{suffix}",
                                "All tables. Referenced (master) tables sit above the tables that point to them."
                                + (f"  Sources: {srcs}." if srcs else ""))
            pos = _positions(rows, heights, OV_W, OV_GX, OV_GY)
            shapes = {}
            for tid, (x, y) in pos.items():
                ns, t = tables[tid]
                fill = RGBColor(0xE6, 0xF2, 0xF2) if t.is_view else PALE
                box = _rect(slide.shapes, x, y, OV_W, OV_H, fill, TEAL if t.is_view else NAVY, 0.75)
                _text(box, [[(_trunc(t.name, 26), 8.5, NAVY, True)]], align=PP_ALIGN.CENTER,
                      anchor=MSO_ANCHOR.MIDDLE)
                box.name = f"Table: {t.name}"
                shapes[tid] = box
            self._link(slide, pos, {k: (v, v) for k, v in shapes.items()}, tables)
        return len(pages)

    def _link(self, slide, placed, shapes, tables, prefer_sides: bool = False) -> None:
        drawn = set()
        for tid in placed:
            ns, t = tables[tid]
            for fk in t.foreign_keys:
                hit = self.schema.find_table(fk.referred_table, fk.referred_schema or ns.name, ns.source)
                if not hit or hit[1] is t or id(hit[1]) not in placed or (tid, id(hit[1])) in drawn:
                    continue
                drawn.add((tid, id(hit[1])))
                body, hdr = shapes[tid]
                pbody, phdr = shapes[id(hit[1])]
                _connect(slide, body, hdr, pbody, phdr, fk.inferred,
                         f"{t.name}({', '.join(fk.columns)}) -> {hit[1].name}", prefer_sides)
            for rel in t.relationships:
                hit = self.schema.find_table(rel.target_table, rel.target_schema or ns.name, ns.source)
                if not hit or hit[1] is t or id(hit[1]) not in placed:
                    continue
                pair = frozenset((tid, id(hit[1])))
                if pair in drawn:
                    continue
                drawn.add(pair)
                body, hdr = shapes[tid]
                pbody, phdr = shapes[id(hit[1])]
                named = [x for x in rel.labels if x != "Unlabelled"]
                _connect(slide, body, hdr, pbody, phdr, False,
                         f"{t.name} <-> {hit[1].name}" + (f" ({', '.join(named)})" if named else ""),
                         prefer_sides, association=True)

    def _details(self, graph, comps, tables) -> None:
        lines = {tid: _column_lines(t, self.max_columns) for tid, (_, t) in tables.items()}
        heights = {tid: HEADER_H + len(ls) * LINE_H + 2 * PAD for tid, ls in lines.items()}
        pages = column_pages(graph, comps, heights, _cols(BOX_W, GAP_X), BOTTOM - TOP, GAP_Y)
        for columns in pages:
            pos = _column_positions(columns, heights)
            page_tables = [tables[t][1] for t in pos]
            domains = sorted({t.domain for t in page_tables if t.domain})
            srcs = self._source_text([tables[t][0] for t in pos])
            sub = f"{len(page_tables)} tables" + (f"  ·  {srcs}" if srcs else "") \
                + (f"  ·  {', '.join(domains[:6])}" if domains else "")
            names = [t.business_name or t.name for t in page_tables[:3]]
            slide = self._slide(_trunc("Detail: " + ", ".join(names) + (" …" if len(page_tables) > 3 else ""), 95),
                                sub)
            shapes = {}
            for tid, (x, y) in pos.items():
                ns, t = tables[tid]
                box = Box(ns, t, x, y, heights[tid], 0, lines[tid])
                self._draw_table(slide, box)
                shapes[tid] = (box.body_shape, box.header_shape)
            self._link(slide, pos, shapes, tables, prefer_sides=True)
            slide.notes_slide.notes_text_frame.text = "\n\n".join(_note(tables[tid][0], tables[tid][1])
                                                                    for tid in pos)

    def _draw_table(self, slide, b: Box) -> None:
        group = slide.shapes.add_group_shape()
        group.name = f"Table: {b.table.name}"
        color = TEAL if b.table.is_view else NAVY
        hdr = _rect(group.shapes, b.x, b.y, BOX_W, HEADER_H, color, color)
        prefix = "view  " if b.table.is_view else ""
        _text(hdr, [[(prefix + _trunc(b.table.name, 30 - len(prefix)), 9.5, WHITE, True)],
                    [(_trunc(b.table.business_name or "", 42), 7.5, LIGHT, False)]], anchor=MSO_ANCHOR.MIDDLE)
        hdr.name = f"{b.table.name} header"
        body = _rect(group.shapes, b.x, b.y + HEADER_H, BOX_W, b.h - HEADER_H, WHITE, color)
        paras = []
        for marker, name, dtype in b.lines:
            mcolor = GOLD if marker in ("PK", "PF") else BLUE
            runs = [(f"{marker:<3}" if marker else "     ", 7, mcolor, True), (name, 8, INK, marker in ("PK", "PF"))]
            if dtype:
                runs.append(("  " + dtype, 7, GREY, False))
            paras.append(runs)
        _text(body, paras)
        body.text_frame.margin_top = Inches(PAD)
        body.name = b.table.name
        b.header_shape, b.body_shape = hdr, body

    # ------------------------------------------------------------------ build
    def build(self, path: Path) -> Path:
        graph = build_graph(self.schema)
        tables = {id(t): (ns, t) for ns, t in self.schema.all_tables()}
        comps = components(graph, {tid: t.name for tid, (_, t) in tables.items()})
        self._title_slide()
        self._overview(graph, comps, tables)
        self._details(graph, comps, tables)
        total = len(self.prs.slides)
        for i, slide in enumerate(self.prs.slides, 1):
            if i > 1:
                self._footer(slide, i, total, legend=True)
        self.prs.core_properties.title = self.title
        if self.author:
            self.prs.core_properties.author = self.author
        path.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(path)
        return path


def build_er_pptx(schema: DatabaseSchema, path: Path, max_columns: int = 14, title: str | None = None,
                  author: str | None = None) -> Path:
    return ERDiagramBuilder(schema, max_columns, title, author).build(path)
