"""Excel data dictionary: Overview (with sources), Tables, Columns, Relationships (keys and associations)."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from ..models import PII_CATEGORIES, SOURCE_LABELS, DatabaseSchema
from ..naming import singular_phrase

FONT = "Arial"
NAVY = "1F3864"
HEADER_FILL = PatternFill("solid", start_color=NAVY)
INPUT_FILL = PatternFill("solid", start_color="FFF2CC")       # cells reviewers fill in
INFERRED_FILL = PatternFill("solid", start_color="FCE4D6")
HEURISTIC_FILL = PatternFill("solid", start_color="EDEDED")
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _font(bold=False, color="000000", size=10, italic=False, underline=None):
    return Font(name=FONT, bold=bold, color=color, size=size, italic=italic, underline=underline)


def _header(ws, headers: list[str], widths: list[int]) -> None:
    for i, (h, w) in enumerate(zip(headers, widths), 1):
        cell = ws.cell(row=1, column=i, value=h)
        cell.font = _font(bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"


def _row(ws, r: int, values: list, wrap_cols: set[int] = frozenset()) -> None:
    for i, v in enumerate(values, 1):
        cell = ws.cell(row=r, column=i, value=v)
        cell.font = _font()
        cell.border = BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=i in wrap_cols)


CURATED_FILL = PatternFill("solid", start_color="E2EFDA")


def _fk_text(fk, ns_name) -> str:
    target = f"{fk.referred_schema + '.' if fk.referred_schema and fk.referred_schema != ns_name else ''}{fk.referred_table}"
    return f"{target}({', '.join(fk.referred_columns)})" if fk.referred_columns else target


class _Cols:
    """Header name -> column letter, so formulas stay right whatever columns a sheet has."""

    def __init__(self, headers: list[str]):
        self.headers = headers

    def n(self, name: str) -> int:
        return self.headers.index(name) + 1

    def __getitem__(self, name: str) -> str:
        return get_column_letter(self.n(name))


def _values(obj) -> str:
    vals = obj.extras.get("allowed_values") or []
    more = obj.extras.get("allowed_values_more") or 0
    return ", ".join(map(str, vals)) + (f" (+{more} more)" if more else "")



def build_workbook(schema: DatabaseSchema, path: Path, title: str | None = None, author: str | None = None,
                   names=None) -> Path:
    wb = Workbook()
    ov = wb.active
    ov.title = "Overview"
    ws_t = wb.create_sheet("Tables")
    ws_c = wb.create_sheet("Columns")
    ws_r = wb.create_sheet("Relationships")
    label = schema.schema_label
    src_of = lambda ns: ns.source or ""  # noqa: E731

    # ---------------- Columns (written first so Tables can hyperlink to first rows)
    C = _Cols(["Source", "Schema", "Table", "#", "Column", "Business Name", "Data Type", "Nullable", "PK",
               "References", "Relationship Source", "Description", "Classification", "Tags", "Allowed Values",
               "PII Category", "Description Source", "Reviewed (Y/N)", "Reviewer Notes", "Ontology Term"])
    _header(ws_c, C.headers, [11, 12, 24, 5, 24, 26, 18, 9, 5, 28, 12, 60, 14, 18, 30, 17, 13, 10, 30, 34])
    first_row: dict[tuple, int] = {}
    r = 2
    for ns, t in schema.all_tables():
        first_row[(ns.name, t.name)] = r
        for c in t.columns:
            fk = next((f for f in t.foreign_keys if c.name in f.columns), None)
            _row(ws_c, r, [src_of(ns), label(ns), t.name, c.ordinal, c.name, c.business_name, c.data_type,
                           "Y" if c.nullable else "N", "Y" if c.name in t.primary_key else "",
                           _fk_text(fk, ns.name) if fk else "",
                           ("inferred" if fk.inferred else "declared") if fk else "",
                           c.description, c.classification or "", ", ".join(c.tags), _values(c),
                           c.pii_category or "none", c.description_source or "", "", "",
                           names.term(names.data_props[(ns.name, t.name, c.name)]) if names else ""],
                 wrap_cols={C.n("Description"), C.n("Allowed Values"), C.n("Reviewer Notes")})
            ws_c.cell(row=r, column=C.n("Column")).font = _font(bold=c.name in t.primary_key)
            for h in ("Reviewed (Y/N)", "Reviewer Notes"):
                ws_c.cell(row=r, column=C.n(h)).fill = INPUT_FILL
            r += 1
    last_c = max(r - 1, 2)
    ws_c.auto_filter.ref = f"A1:{get_column_letter(len(C.headers))}{last_c}"
    pii_dv = DataValidation(type="list", formula1=f'"{",".join(PII_CATEGORIES)}"', allow_blank=True)
    yn_dv = DataValidation(type="list", formula1='"Y,N"', allow_blank=True)
    ws_c.add_data_validation(pii_dv)
    ws_c.add_data_validation(yn_dv)
    pii_dv.add(f"{C['PII Category']}2:{C['PII Category']}{last_c}")
    yn_dv.add(f"{C['Reviewed (Y/N)']}2:{C['Reviewed (Y/N)']}{last_c}")
    ds = C["Description Source"]
    ws_c.conditional_formatting.add(f"A2:{ds}{last_c}", FormulaRule(formula=[f'${ds}2="heuristic"'], fill=HEURISTIC_FILL))
    ws_c.conditional_formatting.add(f"{C['Description']}2:{C['Description']}{last_c}",
                                    FormulaRule(formula=[f'${ds}2="curated"'], fill=CURATED_FILL))
    rs = C["Relationship Source"]
    ws_c.conditional_formatting.add(f"{C['References']}2:{rs}{last_c}",
                                    FormulaRule(formula=[f'${rs}2="inferred"'], fill=INFERRED_FILL))

    # ---------------- Relationships: foreign keys, then CRM associations (one row per pair)
    R = _Cols(["Constraint", "From Source", "From Schema", "From Table", "From Columns", "To Source", "To Schema",
               "To Table", "To Columns", "Cardinality", "Kind", "Confidence", "On Delete", "Labels", "Description",
               "Ontology Term"])
    rel_rows: list[list] = []
    tables_by = {(ns.name, t.name): (ns, t) for ns, t in schema.all_tables()}
    for ns, t in schema.all_tables():
        for fk in t.foreign_keys:
            to_ns_name = fk.referred_schema if fk.referred_schema is not None else ns.name
            to_ns, target = tables_by.get((to_ns_name, fk.referred_table), (None, None))
            target_name = target.business_name if target else fk.referred_table
            rel_rows.append([fk.name or "", src_of(ns), label(ns), t.name, ", ".join(fk.columns),
                             src_of(to_ns) if to_ns else "", label(to_ns) if to_ns else (to_ns_name or ""),
                             fk.referred_table, ", ".join(fk.referred_columns), "many-to-one",
                             "inferred" if fk.inferred else "declared", fk.confidence if fk.inferred else None,
                             fk.on_delete or "", "",
                             f"Each {singular_phrase(t.business_name or t.name)} refers to one "
                             f"{singular_phrase(target_name)}" + (" (if set)." if any(
                                 (c := t.column(x)) and c.nullable for x in fk.columns) else "."),
                             names.term(names.obj_props[(ns.name, t.name, tuple(fk.columns))]) if names else ""])
    seen: set = set()
    for ns, t in schema.all_tables():
        for rel in t.relationships:
            to_ns_name = rel.target_schema or ns.name
            pair = frozenset([(ns.name, t.name), (to_ns_name, rel.target_table)])
            if pair in seen or (to_ns_name, rel.target_table) not in tables_by:
                continue
            seen.add(pair)
            to_ns, target = tables_by[(to_ns_name, rel.target_table)]
            key = (ns.name, t.name, to_ns_name, rel.target_table)
            rel_rows.append([rel.name or "", src_of(ns), label(ns), t.name, "", src_of(to_ns), label(to_ns),
                             target.name, "", "many-to-many", "association", None, "", ", ".join(rel.labels),
                             f"A {singular_phrase(t.business_name or t.name)} can be associated with many "
                             f"{singular_phrase(target.business_name or target.name)} records, and vice versa.",
                             names.term(names.assoc_props[key]) if names and key in names.assoc_props else ""])

    # ---------------- Tables
    T = _Cols(["Source", "Schema", "Table", "Business Name", "Domain", "Kind", "Description", "Classification", "Tags",
               "Primary Key", "Columns", "Outgoing Keys", "Incoming Keys", "Associations", "Description Source",
               "Reviewed (Y/N)", "Reviewer Notes", "Ontology Term"])
    _header(ws_t, T.headers, [11, 12, 26, 28, 18, 8, 66, 14, 18, 20, 9, 10, 10, 12, 13, 10, 30, 26])
    r = 2
    for ns, t in schema.all_tables():
        pk = ", ".join(t.primary_key) + (" (inferred)" if t.primary_key_inferred else "")
        s_, sc, tb = T["Source"], T["Schema"], T["Table"]
        cols = (f'=COUNTIFS(Columns!${C["Source"]}:${C["Source"]},""&{s_}{r},Columns!${C["Schema"]}:${C["Schema"]},""&{sc}{r},'
                f'Columns!${C["Table"]}:${C["Table"]},{tb}{r})')

        def rel_count(side: str, kind_test: str) -> str:
            return (f'=COUNTIFS(Relationships!${R[side + " Source"]}:${R[side + " Source"]},""&{s_}{r},'
                    f'Relationships!${R[side + " Schema"]}:${R[side + " Schema"]},""&{sc}{r},'
                    f'Relationships!${R[side + " Table"]}:${R[side + " Table"]},{tb}{r},'
                    f'Relationships!${R["Kind"]}:${R["Kind"]},"{kind_test}")')
        assoc = rel_count("From", "association") + "+" + rel_count("To", "association")[1:]
        _row(ws_t, r, [src_of(ns), label(ns), t.name, t.business_name, t.domain or "", "view" if t.is_view else "table",
                       t.description, t.classification or "", ", ".join(t.tags), pk, cols,
                       rel_count("From", "<>association"), rel_count("To", "<>association"), assoc,
                       t.description_source or "", "", "",
                       names.term(names.cls(ns.name, t.name)) if names else ""],
             wrap_cols={T.n("Description"), T.n("Reviewer Notes")})
        link = ws_t.cell(row=r, column=T.n("Table"))
        link.hyperlink = f"#Columns!{C['Table']}{first_row[(ns.name, t.name)]}"
        link.font = _font(color="0563C1", underline="single")
        if t.description_source == "curated":
            ws_t.cell(row=r, column=T.n("Description")).fill = CURATED_FILL
        for h in ("Reviewed (Y/N)", "Reviewer Notes"):
            ws_t.cell(row=r, column=T.n(h)).fill = INPUT_FILL
        r += 1
    last_t = max(r - 1, 2)
    ws_t.auto_filter.ref = f"A1:{get_column_letter(len(T.headers))}{last_t}"
    yn_t = DataValidation(type="list", formula1='"Y,N"', allow_blank=True)
    ws_t.add_data_validation(yn_t)
    yn_t.add(f"{T['Reviewed (Y/N)']}2:{T['Reviewed (Y/N)']}{last_t}")

    _header(ws_r, R.headers, [22, 11, 12, 24, 22, 11, 12, 24, 20, 13, 11, 11, 10, 24, 60, 34])
    for i, values in enumerate(rel_rows, start=2):
        _row(ws_r, i, values, wrap_cols={R.n("Description")})
        if values[R.n("Kind") - 1] == "inferred":
            for col in range(1, len(R.headers) + 1):
                ws_r.cell(row=i, column=col).fill = INFERRED_FILL
            ws_r.cell(row=i, column=R.n("Confidence")).number_format = "0%"
    ws_r.auto_filter.ref = f"A1:{get_column_letter(len(R.headers))}{max(len(rel_rows) + 1, 2)}"

    # ---------------- Overview
    ov.column_dimensions["A"].width = 34
    for col, w in zip("BCDEF", (70, 16, 14, 10, 10)):
        ov.column_dimensions[col].width = w
    ov.sheet_view.showGridLines = False
    ov["A1"] = title or f"Data Dictionary — {schema.database or 'Database'}"
    ov["A1"].font = _font(bold=True, size=16, color=NAVY)
    doc = schema.documentation
    info = [
        ("Database", schema.database or ""),
        ("Source", "multiple (see Sources)" if schema.is_multi_source() else
         SOURCE_LABELS.get((schema.sources[0].source_type or "").lower(), schema.sources[0].source_type or "")
         if schema.sources else schema.source_type or ""),
        ("Documented at (UTC)", schema.documented_at.strftime("%Y-%m-%d %H:%M") if schema.documented_at else ""),
        ("Description engine", f"{doc.get('provider', '')} {doc.get('model') or ''}".strip()),
        ("Domain context", doc.get("domain_hint") or "—"),
    ]
    if author:
        info.insert(0, ("Prepared by", author))
    row = 3
    for k, v in info:
        ov.cell(row=row, column=1, value=k).font = _font(bold=True)
        ov.cell(row=row, column=2, value=v).font = _font()
        row += 1

    if schema.sources:
        row += 1
        ov.cell(row=row, column=1, value="Sources").font = _font(bold=True, size=12, color=NAVY)
        row += 1
        for i, h in enumerate(["Source", "System and database", "Version", "Tables", "Columns"], 1):
            cell = ov.cell(row=row, column=i, value=h)
            cell.font, cell.fill, cell.border = _font(bold=True, color="FFFFFF"), HEADER_FILL, BORDER
        row += 1
        for src in schema.sources:
            system = SOURCE_LABELS.get((src.source_type or "").lower(), src.source_type or "")
            _row(ov, row, [src.name, " · ".join(x for x in (system, src.database) if x), src.server_version or "",
                           f'=COUNTIF(Tables!{T["Source"]}:{T["Source"]},A{row})',
                           f'=COUNTIF(Columns!{C["Source"]}:{C["Source"]},A{row})'])
            row += 1

    row += 1
    ov.cell(row=row, column=1, value="Summary").font = _font(bold=True, size=12, color=NAVY)
    row += 1
    rk, ck = R["Kind"], C
    stats = [
        ("Tables and views", f"=COUNTA(Tables!{T['Table']}:{T['Table']})-1"),
        ("Columns", f"=COUNTA(Columns!{C['Column']}:{C['Column']})-1"),
        ("Declared relationships", f'=COUNTIF(Relationships!{rk}:{rk},"declared")'),
        ("Inferred relationships (review)", f'=COUNTIF(Relationships!{rk}:{rk},"inferred")'),
        ("Associations (many-to-many)", f'=COUNTIF(Relationships!{rk}:{rk},"association")'),
        ("Columns flagged as PII",
         f"=COUNTA(Columns!{ck['PII Category']}:{ck['PII Category']})-1-COUNTIF(Columns!{ck['PII Category']}:{ck['PII Category']},\"none\")"),
        ("Columns with a classification", f"=COUNTA(Columns!{ck['Classification']}:{ck['Classification']})-1"),
        ("Columns with picklist values", f"=COUNTA(Columns!{ck['Allowed Values']}:{ck['Allowed Values']})-1"),
        ("Descriptions written by people", f'=COUNTIF(Columns!{ds}:{ds},"curated")'),
        ("Descriptions from source comments", f'=COUNTIF(Columns!{ds}:{ds},"source")'),
        ("Descriptions from LLM", f'=COUNTIF(Columns!{ds}:{ds},"llm")'),
        ("Descriptions from naming rules", f'=COUNTIF(Columns!{ds}:{ds},"heuristic")'),
        ("Columns reviewed", f'=COUNTIF(Columns!{ck["Reviewed (Y/N)"]}:{ck["Reviewed (Y/N)"]},"Y")'),
    ]
    for k, f in stats:
        ov.cell(row=row, column=1, value=k).font = _font()
        c = ov.cell(row=row, column=2, value=f)
        c.font = _font(bold=True)
        c.alignment = Alignment(horizontal="left")
        c.number_format = "#,##0"
        row += 1
    row += 1
    ov.cell(row=row, column=1, value="How to use this workbook").font = _font(bold=True, size=12, color=NAVY)
    row += 1
    legend = [
        ("Yellow cells", "For reviewers: set Reviewed to Y/N and add notes. Everything else is generated."),
        ("Green descriptions", "Written by a person (Schema Extractor editor or descriptions sheet); kept as is."),
        ("Grey rows (Columns)", "Description generated from naming rules, not an LLM or source comment; review first."),
        ("Orange cells", "Relationship inferred from naming conventions, not declared in the source; confirm or reject."),
        ("Description Source", "curated = written by a person; source = comment or help text in the database or CRM; "
                               "llm = generated by the LLM; heuristic = naming rules."),
        ("Classification and Tags", "Data-governance labels set in Schema Extractor, carried through unchanged."),
        ("Allowed Values", "Picklist values defined in the source (Salesforce / HubSpot)."),
        ("Associations", "CRM links with no key column (e.g. HubSpot contact ↔ company), listed once per pair."),
        ("PII Category", ", ".join(PII_CATEGORIES) + ". Suggested; confirm with your data-protection policy."),
        ("Navigation", "Click a table name on the Tables sheet to jump to its columns."),
        ("Ontology Term", "The matching class / property in the generated OWL ontology (.ttl / .owl)."),
    ]
    for k, v in legend:
        ov.cell(row=row, column=1, value=k).font = _font(bold=True)
        c = ov.cell(row=row, column=2, value=v)
        c.font = _font()
        c.alignment = Alignment(wrap_text=True, vertical="top")
        row += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
