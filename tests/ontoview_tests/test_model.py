import json

import pytest
import rdflib

from ontoview.loader import OntologyLoadError, load
from ontoview.model import build_model
from ontoview_tests_paths import SAMPLE


def _edges(model, kind):
    return {(model.nodes[e.source].qname, model.nodes[e.target].qname, e.label) for e in model.edges if e.kind == kind}


def test_stats_and_title(model):
    s = model.stats()
    assert model.title == "Sample CDP Ontology - Hospital business unit"
    assert (s["classes"], s["object properties"], s["datatype properties"]) == (22, 14, 12)
    assert (s["individuals"], s["concept schemes"], s["concepts"], s["external classes"]) == (2, 2, 6, 8)
    assert dict(model.namespaces()) == {"hc": 18, "cdp": 14, "fhir": 8}


def test_subclass_and_object_properties(model):
    assert ("hc:Patient", "cdp:Customer", "subClassOf") in _edges(model, "subclass")
    props = _edges(model, "object_property")
    assert ("hc:Encounter", "hc:Facility", "at facility") in props
    # union domain expanded into two edges
    assert ("hc:Encounter", "hc:Patient", "encounter of") in props
    assert ("hc:Appointment", "hc:Patient", "encounter of") in props


def test_restrictions(model):
    r = _edges(model, "restriction")
    assert ("cdp:ChildRecord", "cdp:ParentRecord", "∃ has parent") in r
    assert ("hc:BillLineItem", "hc:Bill", "∀ part of bill") in r
    assert ("hc:Encounter", "hc:Patient", "encounter of [1]") in r


def test_disjoint_mapping_skos_individuals(model):
    assert ("hc:InpatientEncounter", "hc:OutpatientEncounter", "disjoint") in _edges(model, "disjoint")
    assert ("hc:Patient", "fhir:Patient", "closeMatch") in _edges(model, "mapping")
    assert model.nodes["http://hl7.org/fhir/Patient"].kind == "external"
    assert ("cdp:chWhatsApp", "cdp:chSMS", "broader") in _edges(model, "skos")
    assert ("cdp:brand_HOSP", "cdp:Brand", "instance of") in _edges(model, "instance")
    assert ("cdp:brand_HOSP", "cdp:tenant_b9B", "owned by") in _edges(model, "assertion")
    assert ("hc:Patient", "hc:GenderScheme", "gender codes") in _edges(model, "codelist")


def test_attributes_keep_annotations_and_are_json_safe(model, uri):
    attrs = {a["label"]: a for a in model.attributes[uri("hc:Patient")]}
    assert set(attrs) == {"UHID", "date of birth", "gender"}
    uhid = attrs["UHID"]
    assert uhid["source table"] == "Hospital/Parent_CIHMaster" and uhid["sensitivity"] == "PII"
    assert uhid["fill rate"] == pytest.approx(0.99) and uhid["range"] == "xsd:string"
    assert attrs["gender"]["code list"] == "hc:GenderScheme"
    json.dumps(model.attributes)        # Dash must be able to serialise it


@pytest.mark.parametrize("fmt,name", [("xml", "x.owl"), ("json-ld", "x.jsonld"), ("nt", "x.nt"), ("n3", "x.n3")])
def test_formats_round_trip(fmt, name):
    g = rdflib.Graph()
    g.parse(SAMPLE)
    data = g.serialize(format=fmt)
    graph, log = load([(name, data)])
    m = build_model(graph, log)
    base = build_model(*load([(SAMPLE.name, SAMPLE.read_text())]))
    assert m.stats() == base.stats()
    # prefixes are recovered even when the serialisation dropped them
    assert {ns for ns, _ in m.namespaces()} >= {"cdp", "fhir"}


def test_format_sniffing_without_extension():
    graph, log = load([("download", SAMPLE.read_text())])
    assert "turtle" in log[0] and len(graph) == 299


def test_multiple_files_merge(tmp_path):
    extra = '@prefix cc: <https://example.org/cdp/cards#> . @prefix owl: <http://www.w3.org/2002/07/owl#> . ' \
            '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . ' \
            'cc:Cardholder a owl:Class ; rdfs:subClassOf <https://example.org/cdp#Customer> .'
    graph, log = load([(SAMPLE.name, SAMPLE.read_text()), ("cards.ttl", extra)])
    m = build_model(graph, log)
    assert len(log) == 2
    assert "cc:Cardholder" in {n.qname for n in m.nodes.values()}
    assert any(e.kind == "subclass" and m.nodes[e.target].label == "Customer" and m.nodes[e.source].label == "Cardholder"
               for e in m.edges)


def test_bad_input():
    with pytest.raises(OntologyLoadError):
        load([("notes.txt", "this is not RDF at all {")])


def test_rdfs_only_and_unbound_namespaces():
    ttl = """<http://a.org/onto/v2/Animal> a <http://www.w3.org/2000/01/rdf-schema#Class> .
    <http://a.org/onto/v2/Dog> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <http://a.org/onto/v2/Animal> ."""
    m = build_model(*load([("a.ttl", ttl)]))
    assert {n.qname for n in m.nodes.values()} == {"onto:Animal", "onto:Dog"}
