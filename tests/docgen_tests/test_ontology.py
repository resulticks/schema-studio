import asyncio

import rdflib
from openpyxl import load_workbook
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

from docgen.config import get_settings
from docgen.models import DocumentOptions
from docgen.outputs.ontology import OntologyNames, xsd_type
from docgen.pipeline import run

BASE = "https://ontology.example.com/hospital#"


def _run(example, tmp_path, name="hospital.json", **opts):
    opts = {"ontology_base_iri": BASE, "ontology_prefix": "hosp", **opts}
    schema, _, paths = asyncio.run(run(example(name), DocumentOptions(**opts), get_settings(), tmp_path, filename=name))
    return schema, {p.suffix: p for p in paths}


def test_turtle_and_rdfxml_are_the_same_graph(example, tmp_path):
    _, files = _run(example, tmp_path, outputs=["ttl", "owl"])
    ttl, owl = rdflib.Graph(), rdflib.Graph()
    ttl.parse(files[".ttl"])
    owl.parse(files[".owl"], format="xml")
    assert len(ttl) > 1000 and ttl.isomorphic(owl)
    assert ("hosp", rdflib.URIRef(BASE)) in [(p, rdflib.URIRef(str(n))) for p, n in ttl.namespaces()]


def test_mapping(example, tmp_path):
    schema, files = _run(example, tmp_path, outputs=["ttl"])
    g = rdflib.Graph()
    g.parse(files[".ttl"])
    H = rdflib.Namespace(BASE)
    classes = set(g.subjects(RDF.type, OWL.Class))
    assert len(classes) == schema.summary()["tables"]
    assert len(set(g.subjects(RDF.type, OWL.DatatypeProperty))) == schema.summary()["columns"]
    fks = schema.summary()["foreign_keys_declared"] + schema.summary()["foreign_keys_inferred"]
    assert len(set(g.subjects(RDF.type, OWL.ObjectProperty))) == fks

    assert (H.Patient, RDFS.label, rdflib.Literal("Patient", lang="en")) in g
    assert (H.Patient, SKOS.altLabel, rdflib.Literal("patients")) in g
    assert (H.Patient, H.sourceTable, rdflib.Literal("main.patients")) in g
    dob = H.patientDateOfBirth
    assert (dob, RDFS.domain, H.Patient) in g and (dob, RDFS.range, XSD.date) in g
    assert (dob, H.sensitivity, rdflib.Literal("quasi_identifier")) in g
    # declared, mandatory FK -> functional object property + exactly-1 restriction
    op = H.admissionPatient
    assert (op, RDF.type, OWL.FunctionalProperty) in g
    assert (op, RDFS.domain, H.Admission) in g and (op, RDFS.range, H.Patient) in g
    restr = [r for r in g.objects(H.Admission, RDFS.subClassOf) if (r, OWL.onProperty, op) in g]
    assert restr and (restr[0], OWL.onClass, H.Patient) in g
    # inferred FK carries its provenance
    inferred = [p for p in g.subjects(H.inferred, rdflib.Literal(True))]
    assert len(inferred) == schema.summary()["foreign_keys_inferred"]
    assert all((p, H.confidence, None) in g for p in inferred)


def test_excel_terms_resolve_to_ontology(example, tmp_path):
    _, files = _run(example, tmp_path, outputs=["xlsx", "ttl"])
    g = rdflib.Graph()
    g.parse(files[".ttl"])
    wb = load_workbook(files[".xlsx"])
    terms = [r[-1] for sh in ("Tables", "Columns", "Relationships") for r in wb[sh].iter_rows(min_row=2, values_only=True)]
    assert terms and all(t.startswith("hosp:") for t in terms)
    assert all((rdflib.URIRef(BASE + t.split(":", 1)[1]), None, None) in g for t in terms)


def test_names_unique_and_defaults(example):
    from docgen.pipeline import prepare
    from docgen.enrich import apply_heuristics
    schema, _, _ = prepare(example("hospital.csv"), DocumentOptions(), filename="hospital.csv")
    for _, t in schema.all_tables():
        apply_heuristics(t, False)
    n = OntologyNames(schema)
    locals_ = list(n.classes.values()) + list(n.data_props.values()) + list(n.obj_props.values())
    assert len(locals_) == len(set(locals_))
    assert n.prefix == "hospital" and n.base.endswith("#")
    assert n.obj_props[("main", "admissions", ("doc_id",))] == "admissionDoctor"


def test_xsd_mapping():
    assert xsd_type("INTEGER") == XSD.integer and xsd_type("bigint") == XSD.long
    assert xsd_type("NUMERIC(12, 2)") == XSD.decimal and xsd_type("double precision") == XSD.double
    assert xsd_type("TIMESTAMP") == XSD.dateTime and xsd_type("date") == XSD.date
    assert xsd_type("boolean") == XSD.boolean and xsd_type("varchar(40)") == XSD.string
    assert xsd_type("objectId") == XSD.string
