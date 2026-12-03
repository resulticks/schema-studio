import asyncio

from openpyxl import load_workbook
from pptx import Presentation
from pptx.oxml.ns import qn

from docgen.config import get_settings
from docgen.models import DocumentOptions
from docgen.pipeline import run


def _build(example, tmp_path, name="hospital.json", **opts):
    schema, _, paths = asyncio.run(run(example(name), DocumentOptions(**opts), get_settings(), tmp_path,
                                       filename=name))
    return schema, {p.suffix: p for p in paths}


def test_all_outputs(example, tmp_path):
    schema, files = _build(example, tmp_path, domain_hint="hospital")
    assert set(files) == {".json", ".sql", ".dbml", ".xlsx", ".pptx", ".ttl", ".owl"}

    sql = files[".sql"].read_text()
    assert "COMMENT ON COLUMN" in sql
    assert "-- ALTER TABLE" in sql and "confidence" in sql      # inferred FKs commented out
    dbml = files[".dbml"].read_text()
    assert "// inferred" in dbml and "note:" in dbml

    wb = load_workbook(files[".xlsx"])
    assert wb.sheetnames == ["Overview", "Tables", "Columns", "Relationships"]
    cols = wb["Columns"]
    assert cols.max_row - 1 == schema.summary()["columns"]
    th = {c.value: c.column_letter for c in wb["Tables"][1]}
    assert wb["Tables"][f"{th['Columns']}2"].value.startswith("=COUNTIFS(")
    assert wb["Tables"][f"{th['Table']}2"].hyperlink is not None
    assert wb["Tables"][f"{th['Ontology Term']}2"].value.startswith("hospital:")
    rh = [c.value for c in wb["Relationships"][1]]
    rel = [r for r in wb["Relationships"].iter_rows(min_row=2, values_only=True)]
    assert len(rel) == schema.summary()["foreign_keys_declared"] + schema.summary()["foreign_keys_inferred"]
    assert any("(if set)" in r[rh.index("Description")] for r in rel)

    prs = Presentation(files[".pptx"])
    slides = list(prs.slides)
    assert len(slides) >= 3
    groups = sum(1 for s in slides[2:] for sh in s.shapes if sh.shape_type == 6)   # GROUP
    assert groups == schema.summary()["tables"]                                   # every table once
    connectors = [sh for s in slides for sh in s.shapes if sh.shape_type is None or "Connector" in sh.name
                  or sh._element.tag == qn("p:cxnSp")]
    glued = [c for c in connectors if c._element.find(".//" + qn("a:stCxn")) is not None
             and c._element.find(".//" + qn("a:endCxn")) is not None]
    assert glued and len(glued) == len(connectors)       # every connector attached at both ends
    assert slides[2].has_notes_slide and "patients" in slides[2].notes_slide.notes_text_frame.text


def test_selected_outputs_and_large_schema(tmp_path):
    lines = ["table,column,type,references"]
    for i in range(60):
        lines.append(f"t{i:02d},id,int,")
        lines.append(f"t{i:02d},name,text,")
        if i:
            lines.append(f"t{i:02d},parent_id,int,t{(i - 1) // 3:02d}(id)")
    text = "\n".join(lines)
    schema, _, paths = asyncio.run(run(text, DocumentOptions(outputs=["pptx", "xlsx"]), get_settings(), tmp_path))
    assert sorted(p.suffix for p in paths) == [".pptx", ".xlsx"]
    prs = Presentation(paths[0] if paths[0].suffix == ".pptx" else paths[1])
    groups = sum(1 for s in prs.slides for sh in s.shapes if sh.shape_type == 6)
    assert groups == 60
    for s in prs.slides:          # nothing placed off-slide
        for sh in s.shapes:
            assert sh.left + sh.width <= prs.slide_width and sh.top + sh.height <= prs.slide_height
