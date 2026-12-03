> Part of **RESUL - Schema Manager**: see the [main README](../README.md), including **Install** for setting up the virtual environment on macOS, Linux and Windows. Run the commands below from the package root with the environment active.

# Schema DocGen

A FastAPI microservice that takes a database schema as JSON, Markdown, DBML or CSV and produces:

- **A structured relational schema**: an enriched canonical JSON, ANSI SQL DDL with `COMMENT ON` descriptions, and DBML with notes.
- **An Excel data dictionary**: Overview, Tables, Columns and Relationships sheets, with business names, descriptions, domains, PII categories and review columns.
- **An editable ER diagram in PowerPoint**: every table is a native grouped shape, and every relationship is a connector glued to the tables, so dragging a table in PowerPoint brings its lines along.
- **An OWL 2 ontology** (new in v1.1), in Turtle (`.ttl`) and RDF/XML (`.owl`, opens in Protégé): one class per table, a datatype property per column and an object property per foreign key, annotated with source metadata. It opens directly in OntoView.

Business names and descriptions come from an LLM (Claude, OpenAI, Gemini, or any OpenAI-compatible hosted model) or, offline, from built-in naming rules.

v1.2 reads everything Schema Extractor 1.3.2 writes, including multi-source catalogs that mix databases with Salesforce and HubSpot, and carries the extractor's curated descriptions, business names, classifications, tags, picklist values and CRM associations into every output. Text a person wrote in the extractor is never replaced by the LLM.

## Inputs

| Format   | Accepted shapes                                                                                                 |
| -------- | --------------------------------------------------------------------------------------------------------------- |
| JSON     | schema-extractor output (`namespaces`), `{"tables": [...]}`, or a bare list of tables                           |
| Markdown | schema-extractor data dictionaries, or any doc with a heading per table followed by a pipe table                |
| DBML     | dbdiagram.io syntax: `Project`, `Table` (settings, notes, `indexes`), `Ref` lines/blocks, inline `ref:`         |
| CSV      | one row per column; headers are matched flexibly (`information_schema` exports, MySQL `COLUMN_KEY`, `fk_table`) |
| CSV      | the Schema Extractor descriptions sheet (`source, schema, table, column, object_type, ... include`)             |

The format is detected from the file extension or the content. Comments already in the source are kept as descriptions unless `overwrite_existing_descriptions` is set; descriptions written by a person are always kept.

## Schema Extractor 1.3.2 input

Every extractor format is understood. The JSON catalog is the lossless one; use it when you can.

| Extractor metadata                           | JSON | Markdown | DBML | Descriptions CSV |
| -------------------------------------------- | ---- | -------- | ---- | ---------------- |
| Sources (name, type, database, version)      | yes  | yes      | name | name             |
| `source.schema` namespaces                   | yes  | yes      | yes  | yes              |
| Tables, views, columns, types, nullability   | yes  | yes      | yes  | no nullability   |
| Primary and foreign keys, incl. cross-schema | yes  | yes      | yes  | no               |
| Curated descriptions and business names      | yes  | yes      | yes  | yes              |
| Curated vs source comment, told apart        | yes  | no       | no   | yes              |
| Classification and tags                      | yes  | yes      | yes  | yes              |
| Picklist values (Salesforce, HubSpot)        | yes  | yes      | no   | no               |
| CRM associations with labels                 | yes  | yes      | yes  | no               |
| Excluded tables and columns (`include = N`)  | gone | gone     | gone | dropped          |

Markdown and DBML can't tell a curated description from a database comment, so both are recorded as `source`; both are still kept unless you ask to overwrite comments.

The descriptions CSV can also be applied on top of any input (`--descriptions` on the CLI, a `descriptions` file on the API). Filled cells win, blank cells leave values alone, and `include = N` drops the table or column together with any keys and associations that pointed at it. Rows match on source, schema, table and column; source and schema can be left blank when the name is unambiguous.

## What it adds

| Step                   | Detail                                                                                                                                                                                                                                                                                                                                                                        |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Relationship inference | Missing PKs (`id`, `<table>_id`) and FKs: same name as another table's distinctive PK (`patient_no`), `<entity>_id` to the matching table, abbreviated prefixes (`hod_emp_id` → employees). Each inferred FK has a confidence score and is marked as inferred everywhere. Inference stays inside one source, and Salesforce objects (whose keys are complete) are left alone. |
| LLM documentation      | One call per table (large tables are split into chunks), with the database name, source system, domain hint, related tables, associations, picklist values, classifications and existing text as context. Returns business name, description, domain and PII category.                                                                                                        |
| Curated text           | Descriptions and business names written by a person are sent as context marked `curated` and never replaced, even with `overwrite_existing_descriptions`. A PII, Financial or Health classification sets the PII category when the model says `none`.                                                                                                                         |
| Safety nets            | Retries with backoff on 429/5xx, a strict-JSON retry, a per-table fallback to naming rules if the LLM fails, and an on-disk cache so reruns cost nothing.                                                                                                                                                                                                                     |

## LLM providers

| Provider    | Configure                                                            | Default model       |
| ----------- | -------------------------------------------------------------------- | ------------------- |
| `anthropic` | `ANTHROPIC_API_KEY`                                                  | `claude-sonnet-5-5` |
| `openai`    | `OPENAI_API_KEY` (optionally `DOCGEN_OPENAI_BASE_URL` for a proxy)   | `gpt-4.1-mini`      |
| `gemini`    | `GEMINI_API_KEY`                                                     | `gemini-2.5-flash`  |
| `hosted`    | `DOCGEN_HOSTED_BASE_URL` + `DOCGEN_HOSTED_MODEL` (OpenAI-compatible) | none, must be set   |
| `heuristic` | nothing; offline naming rules                                        | n/a                 |

Override a default with `DOCGEN_<PROVIDER>_MODEL` or per request with `model`. `hosted` covers vLLM, Ollama (`/v1`), LM Studio, TGI, LiteLLM and gateways. Set `DOCGEN_HOSTED_JSON_MODE=true` only if your server supports `response_format`. No vendor SDKs are needed; all calls are plain HTTPS. API keys come from the environment only, never from requests.

## Run

```bash
pip install -r requirements.txt
cp .env.example .env            # add the keys you need
python -m studio serve        # docs at http://localhost:8080/docgen/docs
```

CLI:

```bash
python -m studio document examples/docgen/hospital.json --provider anthropic --domain "hospital patient management" --out ./docs
python -m studio document schema.dbml --provider hosted --model qwen2.5:32b-instruct
python -m studio document columns.csv --output xlsx --output pptx --max-columns 20
python -m studio document schema.json --output ttl --output owl --ontology-iri "https://ontology.example.com/hospital#" --ontology-prefix hosp
python -m studio document examples/docgen/landscape_v132.json --descriptions examples/docgen/landscape_v132_descriptions.csv --provider anthropic
```

## API

| Method | Path                         | Purpose                                                                   |
| ------ | ---------------------------- | ------------------------------------------------------------------------- |
| GET    | `/health`                    | Liveness                                                                  |
| GET    | `/v1/providers`              | Which providers are configured, and their default models                  |
| POST   | `/v1/parse`                  | Parse and normalize only (no LLM), to check what was understood           |
| POST   | `/v1/jobs?wait=false`        | Upload a schema and start a job (`wait=true` runs it synchronously)       |
| GET    | `/v1/jobs/{id}`              | Status, progress (`tables_done`/`tables_total`), summary, files, warnings |
| GET    | `/v1/jobs/{id}/files/{name}` | Download one output                                                       |
| GET    | `/v1/jobs/{id}/download`     | Download all outputs as a zip                                             |

```bash
curl -s -X POST localhost:8080/docgen/v1/jobs \
  -F file=@examples/docgen/hospital.md \
  -F 'options={"provider":"gemini","domain_hint":"hospital patient management","outputs":["xlsx","pptx","sql"]}'

curl -s -X POST 'localhost:8080/docgen/v1/jobs?wait=true' \
  -F file=@catalog.json -F descriptions=@descriptions.csv        # Schema Extractor catalog + sheet
```

`options` fields:

| Field                             | Default          | Meaning                                                     |
| --------------------------------- | ---------------- | ----------------------------------------------------------- |
| `provider`                        | `heuristic`      | `anthropic`, `openai`, `gemini`, `hosted`, `heuristic`      |
| `model`                           | provider default | Model override                                              |
| `domain_hint`                     | none             | Business context; markedly improves LLM descriptions        |
| `language`                        | `English`        | Language for names and descriptions                         |
| `infer_relationships`             | `true`           | Infer missing PKs/FKs                                       |
| `overwrite_existing_descriptions` | `false`          | Replace comments from the source (never curated text)       |
| `include_views`                   | `true`           | Document views too                                          |
| `outputs`                         | all              | Any of `json`, `sql`, `dbml`, `xlsx`, `pptx`, `ttl`, `owl`  |
| `max_columns_per_box`             | `14`             | Columns shown per table in the ER diagram (rest summarised) |
| `title`, `author`                 | none             | Title, and a "Prepared by" line in the deck and workbook    |

## Outputs in detail

**Excel**: The Overview lists the sources (system, database, version) with live table and column counts. Tables and Columns carry Source, Classification and Tags; Columns also lists Allowed Values (picklists). The Tables sheet links each table name to its columns, and its counts (columns, outgoing and incoming keys, associations) are live `COUNTIFS` formulas keyed on source, schema and table. The Columns sheet has dropdowns for PII category and Reviewed, greys out rows whose descriptions came from naming rules, and shades curated descriptions green. The Relationships sheet lists foreign keys and then CRM associations (many-to-many, with their labels, once per pair), and highlights inferred links in orange with their confidence. Yellow cells are for reviewers.

**PowerPoint**:
- **Title slide.**
- **Overview:** every table as a name box, with referenced (master) tables placed above the tables that point to them.
- **Detail slides:** full table boxes laid out left to right. Masters are on the left, and each slide holds a parent with its children and grandchildren, so relationships stay visible.

FK lines inside each box show the referenced table (`→ patients`), so links to tables on other slides still read. Solid connectors are declared FKs, dashed are inferred, and arrows point to the referenced table. Dotted purple connectors are CRM associations, with their labels in the connector name. Slide subtitles name the sources on the slide. Table descriptions, classifications and associations are in the speaker notes.

**Ontology**: The ontology is built with rdflib, so it is always syntactically valid, and the `.ttl` and `.owl` files contain the same graph.

| Schema element       | Ontology term                                                                                                                                                                              |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Table or view        | `owl:Class` named from the singular business name (`Patient`, `OutpatientVisit`); `skos:altLabel` = physical name                                                                          |
| Column               | `owl:DatatypeProperty` (`patientDateOfBirth`), domain = its class, range = XSD type mapped from the source type                                                                            |
| Foreign key          | `owl:ObjectProperty` + `owl:FunctionalProperty` (`admissionDoctor`, label "has doctor"), domain → range                                                                                    |
| NOT NULL foreign key | also an `owl:qualifiedCardinality 1` restriction on the class                                                                                                                              |
| Inferred foreign key | same, annotated `inferred true` with its `confidence`                                                                                                                                      |
| CRM association      | two `owl:ObjectProperty` terms linked by `owl:inverseOf` (`contactAssociatedWithCompany`), not functional, annotated with each `associationLabel`                                          |
| Descriptions         | `rdfs:label` (business name) and `rdfs:comment` (description) in the chosen language                                                                                                       |
| Source metadata      | annotation properties `sourceSystem`, `sourceTable`, `sourceColumn`, `sourceDataType`, `nullable`, `primaryKey`, `sensitivity` (PII category), `descriptionSource`, `domainArea`, `isView` |
| Governance           | annotation properties `classification`, `tag` (one per tag) and `allowedValue` (one per picklist value)                                                                                    |

Every sheet of the Excel workbook has an **Ontology Term** column (`hosp:Patient`, `hosp:patientDateOfBirth`, `hosp:admissionDoctor`) that points at the matching class or property, so reviewers can trace a row to the ontology.

**SQL**: Inferred foreign keys are written as commented-out `ALTER TABLE` statements with their confidence, so nothing unconfirmed becomes a constraint by accident. Salesforce and HubSpot objects become landing tables with their field types mapped to SQL (`string(255)` → `VARCHAR(255)`, `currency(18,2)` → `DECIMAL(18,2)`, `enumeration` → `VARCHAR(255)`). Picklist values, classifications and tags are trailing comments, and associations are noted above each table.

**DBML**: Notes use the extractor's layout (`Business name — description [Classification, tag]`), views are marked `VIEW`, and associations are `<>` refs, so DocGen's DBML reads back in without loss.

## Changes in v1.2

- **Schema Extractor 1.3.2 input:** multi-source catalogs (`source.schema` namespaces, the sources list) in JSON, Markdown and DBML, and the descriptions CSV both as an input and as an overlay (`--descriptions`, API `descriptions`).
- **New metadata everywhere:** curated descriptions and business names, classification, tags, picklist values, CRM associations and source systems reach the Excel, PowerPoint, ontology, SQL, DBML and JSON outputs.
- **Curated text is protected:** marked `curated`, sent to the LLM as context, never overwritten.
- **Source-aware inference and prompts:** no keys inferred across sources or into Salesforce objects; the LLM sees the source system, picklists and associations, and only other tables from the same source.
- **Excel:** Source, Classification, Tags and Allowed Values columns, a Sources table on the Overview, associations on the Relationships sheet. Formulas are built from header names, so they stay correct as columns change.
- **Fixes:** DBML notes containing `[...]` no longer hide the table; a column description mentioning "primary" no longer makes it a key in Markdown; FK targets keep their full `source.schema` qualifier.

## Changes in v1.1

- **Ontology output:** new `ttl` and `owl` outputs, with `ontology_base_iri` and `ontology_prefix` options and matching CLI flags.
- **Excel:** an **Ontology Term** column is added as the last column of the Tables, Columns and Relationships sheets, so existing formulas are unchanged.
- **Markdown:** all Markdown tables are fixed-width.

## Scaling notes

Jobs run in-process (`asyncio`), so run one Uvicorn worker per container, or swap `app/jobs.py` for a queue (Celery/RQ/Arq) with shared storage. LLM concurrency is set by `DOCGEN_LLM_CONCURRENCY`, and responses are cached under `DOCGEN_CACHE_DIR`; delete it to force fresh descriptions.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

The tests cover:
- all four input formats parsing to the same schema;
- Schema Extractor 1.3.2 output (SQLite, DuckDB, Salesforce and HubSpot in one catalog) giving identical tables, columns and keys from JSON, Markdown and DBML, plus the descriptions sheet as input and overlay;
- curated text surviving an LLM run with overwrite on, and the source context the LLM receives;
- each LLM provider's request format and response handling, through a mock HTTP transport;
- 429 retries, response caching and the heuristic fallback;
- the Excel and PowerPoint outputs, including that every connector is glued at both ends and nothing sits off-slide;
- the ontology: Turtle and RDF/XML are the same graph, the class/property/restriction mapping, and that every Excel ontology term exists in the ontology;
- the API, both synchronous and asynchronous.
