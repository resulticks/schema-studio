"""OWL 2 ontology output (Turtle and RDF/XML) from the documented relational schema.

Mapping
- table / view            -> owl:Class (label = business name, altLabel = physical name)
- column                  -> owl:DatatypeProperty with domain = its class and an XSD range
- foreign key             -> owl:ObjectProperty + owl:FunctionalProperty (each row refers to at most one
                             parent); NOT NULL FKs add an "exactly 1" qualified-cardinality restriction
- inferred foreign key    -> same, annotated inferred=true with its confidence
- association (CRM)       -> a pair of owl:ObjectProperty (not functional: many-to-many) linked by owl:inverseOf,
                             annotated with its association labels
- source metadata         -> annotation properties: sourceSystem, sourceTable, sourceColumn, sourceDataType,
                             sensitivity, classification, tag, allowedValue, descriptionSource, primaryKey,
                             nullable, inferred, confidence
The same names are used in the Excel "Ontology Term" column, so the workbook and ontology line up.
"""
from __future__ import annotations

import re
from datetime import date

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SKOS, XSD

from ..models import SOURCE_LABELS, DatabaseSchema, ForeignKey, Namespace as SchemaNs, Table
from ..naming import humanize, singular, singular_name, singular_phrase
from .relational import sql_type

XSD_MAP = [
    (r"bool|^bit$", XSD.boolean),
    (r"bigint|int8|long", XSD.long),
    (r"int|serial|smallint|tinyint", XSD.integer),
    (r"numeric|decimal|money|number", XSD.decimal),
    (r"float|double|real", XSD.double),
    (r"timestamp|datetime|date ?time", XSD.dateTime),
    (r"^date$|^date\(", XSD.date),
    (r"^time", XSD.time),
    (r"blob|binary|bytea|image|bindata", XSD.base64Binary),
]


def xsd_type(data_type: str) -> URIRef:
    t = (data_type or "").strip().lower()
    for pattern, xsd in XSD_MAP:
        if re.search(pattern, t):
            return xsd
    return XSD.string


def _camel(text: str, upper: bool) -> str:
    words = [w for w in re.split(r"[^A-Za-z0-9]+", text) if w]
    if not words:
        return "Thing" if upper else "value"
    out = "".join(w[:1].upper() + w[1:] for w in words)
    out = out if upper else out[:1].lower() + out[1:]
    return ("_" + out) if out[0].isdigit() else out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "schema").lower()).strip("-") or "schema"


def default_prefix(schema: DatabaseSchema) -> str:
    base = re.sub(r"\.(db|duckdb|sqlite3?)$", "", (schema.database or "schema").lower())
    p = re.sub(r"[^a-z0-9]", "", base)[:12] or "schema"
    return ("s" + p) if p[0].isdigit() else p


class OntologyNames:
    """Deterministic, unique local names shared by the ontology and the Excel workbook."""

    def __init__(self, schema: DatabaseSchema, base_iri: str | None = None, prefix: str | None = None):
        self.prefix = prefix or default_prefix(schema)
        self.base = base_iri or f"https://example.org/ontology/{slug(self.prefix)}#"
        if not self.base.endswith(("#", "/")):
            self.base += "#"
        self.classes: dict[tuple, str] = {}
        self.data_props: dict[tuple, str] = {}
        self.obj_props: dict[tuple, str] = {}
        self.assoc_props: dict[tuple, str] = {}      # (ns, table, target_ns, target_table) -> local name
        used: set[str] = set()

        def unique(name: str) -> str:
            candidate, i = name, 2
            while candidate in used:
                candidate, i = f"{name}{i}", i + 1
            used.add(candidate)
            return candidate

        multi_ns = len({ns.name for ns in schema.namespaces}) > 1
        for ns, t in schema.all_tables():
            label = singular_name(t.business_name or humanize(t.name))
            name = _camel(label, True)
            if multi_ns and any(self.classes.get(k) == name for k in self.classes):
                name = _camel(f"{ns.source or ns.name} {label}", True)
            self.classes[(ns.name, t.name)] = unique(name)
        for ns, t in schema.all_tables():
            cls = self.classes[(ns.name, t.name)]
            stem = cls[:1].lower() + cls[1:]
            for c in t.columns:
                prop = _camel(c.business_name or humanize(c.name), True)
                self.data_props[(ns.name, t.name, c.name)] = unique(f"{stem}{prop}")
            for fk in t.foreign_keys:
                self.obj_props[(ns.name, t.name, tuple(fk.columns))] = unique(f"{stem}{_camel(_fk_role(t, fk), True)}")
        for ns, t in schema.all_tables():
            stem = self.classes[(ns.name, t.name)]
            stem = stem[:1].lower() + stem[1:]
            for r in t.relationships:
                target_ns = r.target_schema or ns.name
                if (target_ns, r.target_table) in self.classes:
                    other = self.classes[(target_ns, r.target_table)]
                    self.assoc_props[(ns.name, t.name, target_ns, r.target_table)] = unique(f"{stem}AssociatedWith{other}")

    def cls(self, ns: str | None, table: str) -> str:
        return self.classes[(ns, table)]

    def term(self, local: str) -> str:
        return f"{self.prefix}:{local}"


def _fk_role(t: Table, fk: ForeignKey) -> str:
    """'doc_id' -> 'doctor' when its business name is 'Doctor ID'; else the referenced entity."""
    if len(fk.columns) == 1 and (c := t.column(fk.columns[0])) and c.business_name:
        role = re.sub(r"\s+(id|key|code|number|no)$", "", c.business_name.strip(), flags=re.I)
        if role and role.lower() not in ("id", "key"):
            return role
    return singular(humanize(fk.referred_table))


def build_graph(schema: DatabaseSchema, names: OntologyNames, title: str | None = None,
                author: str | None = None) -> Graph:
    g = Graph()
    V = Namespace(names.base)
    g.bind(names.prefix, V)
    for p, ns in (("owl", OWL), ("rdfs", RDFS), ("xsd", XSD), ("skos", SKOS), ("dcterms", DCTERMS)):
        g.bind(p, ns)

    onto = URIRef(names.base.rstrip("#/"))
    g.add((onto, RDF.type, OWL.Ontology))
    g.add((onto, DCTERMS.title, Literal(title or f"{schema.database or 'Database'} ontology", lang="en")))
    g.add((onto, DCTERMS.created, Literal(date.today().isoformat(), datatype=XSD.date)))
    g.add((onto, OWL.versionInfo, Literal("1.0.0")))
    if author:
        g.add((onto, DCTERMS.creator, Literal(author)))
    doc = schema.documentation
    g.add((onto, RDFS.comment, Literal(
        f"OWL 2 ontology generated from the {'multi-source' if schema.is_multi_source() else schema.source_type or 'relational'} schema of "
        f"{schema.database or 'the database'}"
        + (f" ({', '.join(f'{x.name}: ' + SOURCE_LABELS.get((x.source_type or '').lower(), x.source_type or '?') for x in schema.sources)})"
           if schema.sources else "")
        + ": one class per table, a datatype property per column, an "
        f"object property per foreign key and a pair of object properties per association. Descriptions by {doc.get('provider', 'naming rules')}"
        f"{' (' + doc['model'] + ')' if doc.get('model') else ''}"
        f"{'; domain: ' + doc['domain_hint'] if doc.get('domain_hint') else ''}.", lang="en")))

    labels = {"sourceSystem": "source system", "sourceTable": "source table", "sourceColumn": "source column",
              "sourceDataType": "source data type", "sensitivity": "sensitivity", "classification": "classification",
              "tag": "tag", "allowedValue": "allowed value", "associationLabel": "association label",
              "descriptionSource": "description source", "primaryKey": "primary key", "nullable": "nullable",
              "inferred": "inferred", "confidence": "confidence", "domainArea": "domain area", "isView": "is view"}
    ann = {k: V[k] for k in labels}
    for k, uri in ann.items():
        g.add((uri, RDF.type, OWL.AnnotationProperty))
        g.add((uri, RDFS.label, Literal(labels[k], lang="en")))

    def text(subject, label: str | None, comment: str | None, physical: str | None = None):
        if label:
            g.add((subject, RDFS.label, Literal(label, lang="en")))
        if comment:
            g.add((subject, RDFS.comment, Literal(comment, lang="en")))
        if physical and physical != label:
            g.add((subject, SKOS.altLabel, Literal(physical)))

    tables = {(ns.name, t.name): (ns, t) for ns, t in schema.all_tables()}
    def governance(subject, obj):
        if obj.classification:
            g.add((subject, ann["classification"], Literal(obj.classification)))
        for tag in obj.tags or []:
            g.add((subject, ann["tag"], Literal(tag)))

    for (ns_name, tname), (ns, t) in tables.items():
        C = V[names.cls(ns_name, tname)]
        stype = schema.source_type_of(ns)
        g.add((C, RDF.type, OWL.Class))
        text(C, singular_name(t.business_name or humanize(tname)), t.description, tname)
        g.add((C, ann["sourceTable"], Literal(f"{ns_name}.{tname}" if ns_name else tname)))
        if ns.source:
            system = SOURCE_LABELS.get((stype or "").lower(), stype)
            g.add((C, ann["sourceSystem"], Literal(f"{ns.source} ({system})" if system else ns.source)))
        governance(C, t)
        if t.domain:
            g.add((C, ann["domainArea"], Literal(t.domain)))
        if t.primary_key:
            g.add((C, ann["primaryKey"], Literal(", ".join(t.primary_key))))
        if t.is_view:
            g.add((C, ann["isView"], Literal(True)))
        if t.description_source:
            g.add((C, ann["descriptionSource"], Literal(t.description_source)))

        for c in t.columns:
            P = V[names.data_props[(ns_name, tname, c.name)]]
            g.add((P, RDF.type, OWL.DatatypeProperty))
            g.add((P, RDFS.domain, C))
            g.add((P, RDFS.range, xsd_type(sql_type(c, stype))))
            text(P, c.business_name or humanize(c.name), c.description, c.name)
            g.add((P, ann["sourceTable"], Literal(f"{ns_name}.{tname}" if ns_name else tname)))
            g.add((P, ann["sourceColumn"], Literal(c.name)))
            g.add((P, ann["sourceDataType"], Literal(c.data_type)))
            g.add((P, ann["nullable"], Literal(bool(c.nullable))))
            if c.name in t.primary_key:
                g.add((P, ann["primaryKey"], Literal(True)))
            if c.pii_category and c.pii_category != "none":
                g.add((P, ann["sensitivity"], Literal(c.pii_category)))
            if c.description_source:
                g.add((P, ann["descriptionSource"], Literal(c.description_source)))
            governance(P, c)
            for v in c.extras.get("allowed_values") or []:
                g.add((P, ann["allowedValue"], Literal(str(v))))

        for fk in t.foreign_keys:
            target = tables.get((fk.referred_schema if fk.referred_schema is not None else ns_name, fk.referred_table)) \
                or next(((n, tt) for (n, tn), (_, tt) in tables.items() if tn.lower() == fk.referred_table.lower()), None)
            if target is None:
                continue
            tns = target[0].name if isinstance(target[0], SchemaNs) else target[0]
            R = V[names.cls(tns, target[1].name)]
            OP = V[names.obj_props[(ns_name, tname, tuple(fk.columns))]]
            role = _fk_role(t, fk).lower()
            g.add((OP, RDF.type, OWL.ObjectProperty))
            g.add((OP, RDF.type, OWL.FunctionalProperty))
            g.add((OP, RDFS.domain, C))
            g.add((OP, RDFS.range, R))
            child = singular_phrase(t.business_name or humanize(tname))
            parent = singular_phrase(target[1].business_name or humanize(target[1].name))
            mandatory = all((col := t.column(x)) is not None and not col.nullable for x in fk.columns)
            text(OP, f"has {role}",
                 f"Each {child} refers to {'exactly' if mandatory else 'at most'} one {parent} "
                 f"(via {', '.join(fk.columns)}).")
            g.add((OP, ann["sourceTable"], Literal(f"{ns_name}.{tname}" if ns_name else tname)))
            g.add((OP, ann["sourceColumn"], Literal(", ".join(fk.columns))))
            if fk.inferred:
                g.add((OP, ann["inferred"], Literal(True)))
                if fk.confidence is not None:
                    g.add((OP, ann["confidence"], Literal(round(fk.confidence, 2), datatype=XSD.decimal)))
            if mandatory:
                r = BNode()
                g.add((C, RDFS.subClassOf, r))
                g.add((r, RDF.type, OWL.Restriction))
                g.add((r, OWL.onProperty, OP))
                g.add((r, OWL.qualifiedCardinality, Literal(1, datatype=XSD.nonNegativeInteger)))
                g.add((r, OWL.onClass, R))

        for rel in t.relationships:
            target_ns = rel.target_schema or ns_name
            key = (ns_name, tname, target_ns, rel.target_table)
            if key not in names.assoc_props:
                continue
            _, target = tables[(target_ns, rel.target_table)]
            AP = V[names.assoc_props[key]]
            g.add((AP, RDF.type, OWL.ObjectProperty))
            g.add((AP, RDFS.domain, C))
            g.add((AP, RDFS.range, V[names.cls(target_ns, rel.target_table)]))
            here = singular_phrase(t.business_name or humanize(tname))
            there = singular_name(target.business_name or humanize(target.name))
            named = [x for x in rel.labels if x and x != "Unlabelled"]
            text(AP, f"associated with {there.lower()}",
                 f"A {here} can be associated with many {there.lower()} records and vice versa"
                 + (f" (labels: {', '.join(named)})." if named else "."))
            for label in rel.labels:
                g.add((AP, ann["associationLabel"], Literal(label)))
            inverse = names.assoc_props.get((target_ns, rel.target_table, ns_name, tname))
            if inverse:
                g.add((AP, OWL.inverseOf, V[inverse]))
    return g


def to_turtle(g: Graph) -> str:
    return g.serialize(format="turtle")


def to_rdfxml(g: Graph) -> str:
    return g.serialize(format="pretty-xml")
