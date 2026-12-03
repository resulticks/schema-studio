"""Schema Extractor 1.3.2 output (multi-source catalog: SQLite, DuckDB, Salesforce, HubSpot) in every format."""
import asyncio
import json

import httpx
import pytest
from openpyxl import load_workbook
from pptx import Presentation
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF

from docgen.config import get_settings
from docgen.enrich import document_schema
from docgen.models import DocumentOptions, Provider
from docgen.parsers.csv_parser import apply_descriptions
from docgen.pipeline import prepare, run, write_outputs

FILES = ["landscape_v132.json", "landscape_v132.md", "landscape_v132.dbml"]


def _table(schema, name, source=None):
    hit = schema.find_table(name, source=source)
    assert hit, name
    return hit[1]


@pytest.mark.parametrize("name", FILES)
def test_every_format_reads_losslessly(example, name):
    schema, _, stats = prepare(example(name), DocumentOptions(), filename=name)
    s = schema.summary()
    assert (s["namespaces"], s["tables"], s["columns"], s["foreign_keys_declared"]) == (4, 18, 105, 13)
    assert s["associations"] == 4 and s["sources"] == 4
    assert s["foreign_keys_inferred"] == 0            # nothing guessed across sources or into CRM objects
    assert {(ns.name, ns.source, ns.schema_name) for ns in schema.namespaces} == {
        ("hospital.main", "hospital", "main"), ("cards.cards", "cards", "cards"),
        ("sfdc.sobjects", "sfdc", "sobjects"), ("hubspot.crm", "hubspot", "crm")}

    reference, _, _ = prepare(example("landscape_v132.json"), DocumentOptions())
    keys = lambda sc: {(ns.name, t.name): (t.primary_key, [c.name for c in t.columns]) for ns, t in sc.all_tables()}  # noqa: E731
    assert keys(schema) == keys(reference)                # same tables, columns, order and primary keys

    patients = _table(schema, "patients")
    assert (patients.business_name, patients.classification, patients.tags) == ("Patient", "PII", ["core", "golden-record"])
    assert patients.description.startswith("One row per patient")
    assert patients.column("uhid").classification == "PII"
    assert patients.column("dob").business_name == "Date of Birth"
    assert patients.column("mob_no") is None                         # excluded in the extractor
    assert _table(schema, "v_current_inpatients").is_view

    contacts = _table(schema, "contacts", "hubspot")
    rel = {r.target_table: r.labels for r in contacts.relationships}
    assert rel["companies"] == ["Billing contact", "Unlabelled"] and rel["memberships"] == ["Member"]
    assert contacts.column("email").tags == ["match-key"]
    # FK into another schema of the same source keeps its full "source.schema" name
    lead = _table(schema, "Lead", "sfdc")
    assert {fk.referred_schema for fk in lead.foreign_keys} == {"sfdc.sobjects"}
    if not name.endswith(".dbml"):                                   # DBML has no picklists or source types
        assert _table(schema, "Account", "sfdc").column("Type").extras["allowed_values"][:2] == ["Customer", "Partner"]
        assert {x.name: x.source_type for x in schema.sources}["sfdc"] == "salesforce"


def test_json_marks_curated_vs_source(example):
    schema, _, _ = prepare(example("landscape_v132.json"), DocumentOptions())
    patients = _table(schema, "patients")
    assert patients.description_source == "curated" and patients.name_source == "curated"
    email = _table(schema, "contacts", "hubspot").column("email")
    assert email.description_source == "curated" and email.comment == "A contact's email address"


def test_descriptions_csv_as_input_and_overlay(example):
    csv_text = example("landscape_v132_descriptions.csv")
    alone, _, _ = prepare(csv_text, DocumentOptions(), filename="d.csv")
    assert alone.summary()["sources"] == 4 and alone.find_table("Lead") is None      # include = N
    assert _table(alone, "patients").classification == "PII"

    schema, _, _ = prepare(example("landscape_v132.json"), DocumentOptions())
    result = apply_descriptions(schema, csv_text)
    assert result["dropped"] == 1 and not result["unmatched"] and not result["ambiguous"]
    assert schema.find_table("Lead") is None
    assert all(fk.referred_table != "Lead" for _, t in schema.all_tables() for fk in t.foreign_keys)
    prop = _table(schema, "offers").column("propensity")
    assert (prop.business_name, prop.classification, prop.tags, prop.description_source) == \
        ("Offer Propensity", "Internal", ["model-output"], "curated")


def test_llm_sees_source_context_and_never_overwrites_curated(monkeypatch, example):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    get_settings.cache_clear()
    payloads = []

    def handler(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][0]["content"]
        payload = json.loads(user)
        payloads.append(payload)
        t = payload["table"]
        body = {"table": {"business_name": "LLM name", "description": "LLM text.", "domain": "X"},
                "columns": [{"name": c["name"], "business_name": "LLM col", "description": "LLM col text.",
                             "pii_category": "none"} for c in t["columns"]]}
        return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(body)}]})

    schema, _, _ = prepare(example("landscape_v132.json"), DocumentOptions())

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await document_schema(schema, DocumentOptions(provider=Provider.ANTHROPIC,
                                                                 overwrite_existing_descriptions=True),
                                         get_settings(), http=http)
    out = asyncio.run(go())
    patients = _table(out, "patients")
    assert patients.description.startswith("One row per patient") and patients.business_name == "Patient"
    assert patients.column("uhid").description == "Unique hospital ID printed on the patient card."
    assert patients.column("uhid").pii_category == "direct_identifier"          # from the PII classification
    assert patients.column("fname").description == "LLM col text."

    by_table = {p["table"]["name"]: p for p in payloads}
    acct = by_table["Account"]
    assert acct["source"] == "sfdc" and acct["source_system"] == "Salesforce"
    assert "patients" not in acct["other_tables_in_source"]                     # context stays in the source
    stype = next(c for c in acct["table"]["columns"] if c["name"] == "Type")
    assert stype["allowed_values"][:3] == ["Customer", "Partner", "Prospect"]
    pt = by_table["patients"]["table"]
    assert pt["curated"] is True and pt["classification"] == "PII"
    assert by_table["contacts"]["table"]["associations"][0].startswith("companies (Billing contact")


def test_outputs_carry_the_metadata(example, tmp_path):
    schema, _, paths = asyncio.run(run(example("landscape_v132.md"), DocumentOptions(), get_settings(), tmp_path,
                                       filename="landscape_v132.md"))
    files = {p.suffix: p for p in paths}

    sql = files[".sql"].read_text()
    assert "-- Source sfdc: Salesforce" in sql
    assert '"Name" VARCHAR(255) NOT NULL' in sql and "string(255)" not in sql.split("COMMENT")[0]
    assert "-- Association: contacts <-> companies (Billing contact" in sql
    assert '"lifecyclestage" VARCHAR(255),  -- values: subscriber' in sql

    dbml = files[".dbml"].read_text()
    assert "<>" in dbml and "[PII, core, golden-record]" in dbml and "[note: 'VIEW" in dbml
    again, _, _ = prepare(dbml, DocumentOptions(), filename="x.dbml")        # DocGen DBML reads back in
    assert again.summary()["associations"] == 4
    assert _table(again, "patients").classification == "PII"

    wb = load_workbook(files[".xlsx"])
    cols = [c.value for c in wb["Columns"][1]]
    for h in ("Source", "Classification", "Tags", "Allowed Values"):
        assert h in cols
    rows = list(wb["Columns"].iter_rows(min_row=2, values_only=True))
    uhid = next(r for r in rows if r[cols.index("Column")] == "uhid")
    assert uhid[cols.index("Source")] == "hospital" and uhid[cols.index("Classification")] == "PII"
    rh = [c.value for c in wb["Relationships"][1]]
    kinds = [r[rh.index("Kind")] for r in wb["Relationships"].iter_rows(min_row=2, values_only=True)]
    assert kinds.count("association") == 4 and kinds.count("declared") == 13
    assert any(r[0] == "Sources" for r in wb["Overview"].iter_rows(values_only=True))

    g = Graph().parse(files[".ttl"])
    assoc = [s for s in g.subjects(OWL.inverseOf, None)]
    assert len(assoc) == 8                                              # 4 associations, both directions
    assert any(str(o).startswith("hubspot") for o in g.objects(None, URIRef(str(assoc[0]).split("#")[0] + "#sourceSystem")))
    assert (None, None, Literal("golden-record")) in g
    assert (None, None, Literal("Prospect")) in g                       # picklist value

    prs = Presentation(files[".pptx"])
    names = [sh.name for s in prs.slides for sh in s.shapes]
    assert any("<->" in n for n in names)                              # association connectors
    first = " ".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
    assert "Sources: hospital (SQLite)" in first and "4 associations" in first
