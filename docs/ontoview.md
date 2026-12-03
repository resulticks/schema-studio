> Part of **RESUL - Schema Manager**: see the [main README](../README.md), including **Install** for setting up the virtual environment on macOS, Linux and Windows. Run the commands below from the package root with the environment active.

# OntoView

A Python frontend (Dash + Cytoscape) that reads ontology files and shows their classes and relations as an interactive graph in the browser.

## Run

```bash
pip install -r requirements.txt
python -m studio view                                   # then drop a file onto the page
python -m studio view examples/ontoview/cdp_hospital_sample.ttl  # open a file straight away
python -m studio view cdp_ontology_hospital.ttl cdp_ontology_cards.ttl   # several files are merged
python -m studio view --dir ./ontologies --port 8050    # pick files from a folder in the sidebar
```

Open http://127.0.0.1:8050. Use `--host 0.0.0.0` to share it on your network.

## Supported files

| Extension                 | Format                              |
| ------------------------- | ----------------------------------- |
| `.ttl`                    | Turtle                              |
| `.owl` `.rdf` `.xml`      | RDF/XML (OWL as saved by Protégé)   |
| `.jsonld` `.json`         | JSON-LD                             |
| `.nt` `.n3` `.trig` `.nq` | N-Triples, Notation3, TriG, N-Quads |

If the extension is wrong or missing, the other formats are tried in turn. Prefixes the file doesn't declare are derived from the namespace IRI (`.../healthcare#` → `healthcare`).

## What the graph shows

| Shown as                        | Comes from                                                                                 |
| ------------------------------- | ------------------------------------------------------------------------------------------ |
| Rounded box, coloured by prefix | `owl:Class` / `rdfs:Class`                                                                 |
| Dashed grey box                 | External class: referenced but not defined (e.g. `fhir:Patient`)                           |
| Diamond                         | Named individual                                                                           |
| Hexagon / small ellipse         | SKOS concept scheme / concept                                                              |
| Hollow-arrow grey line          | `rdfs:subClassOf`                                                                          |
| Blue labelled arrow             | Object property, domain → range (`owl:unionOf` domains/ranges expanded)                    |
| Purple dashed arrow             | OWL restriction: `∃` some, `∀` all, `=` value, cardinality in brackets                     |
| Green / red dotted line         | `owl:equivalentClass` / `owl:disjointWith`                                                 |
| Grey dotted arrow               | `skos:closeMatch`, `exactMatch`, `broadMatch`, `narrowMatch`, `relatedMatch`, `owl:sameAs` |
| Orange arrows                   | Instance of a class; relations between individuals                                         |
| Teal arrows                     | SKOS `broader` / `inScheme`; code lists linked from a datatype property                    |

Datatype properties appear as attributes of their domain class rather than as nodes. A class box shows how many it has, and the details panel lists each one with its range and every annotation on it, such as `sourceTable`, `sourceColumn`, `semanticType`, `sensitivity` and `fillRate`.

## Using it

- **Find & focus:** search any class, concept or individual to show only its neighbourhood, from 1 to 4 hops. Click a node, then "Focus graph on this" to move around; "Show whole ontology" goes back.
- **Details panel:** click a node for its IRI, description, super/subclasses, attributes, relations, alignments and concepts. Click a relation for its property, characteristics, inverse and declared domain/range.
- **Filters:** turn namespaces, node kinds and relation kinds on or off; hide unconnected nodes; toggle relation labels.
- **Layouts:** Hierarchy (superclasses on top), Force-directed with no overlaps, a faster force layout, Tree, Concentric, Circle and Grid.
- **Export:** download the current view as PNG or SVG.

## Large ontologies

- **Above 400 nodes:** the view opens on the most connected class and its neighbours. Tick "Draw all" to draw everything.
- **Above 300 nodes:** the hierarchy and force layouts are swapped for the tree layout, because they take 40–70 s on 1,200 nodes in the browser.
- **Parsing:** a 1,200-class, 600-property ontology parses in about 0.25 s, and its initial view appears in about 2–4 s.

Parsed ontologies are held in server memory (the last 8 loads). The app is meant to run locally or for a small team; put it behind a proxy with authentication before exposing it more widely.

## Tests

```bash
pip install -r requirements-dev.txt
playwright install chromium     # only for the browser test; it is skipped otherwise
pytest -q
```
