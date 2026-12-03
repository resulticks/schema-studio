# RESUL - Schema Manager

*Mani Gopalaratnam, Chief Technology Officer, Resulticks*

RESUL - Schema Manager (package and folder name: `schema-studio`) is one package and one service that takes a data estate from connection to ontology:

1. **Extract**: connect databases and CRMs (PostgreSQL, MySQL, SQL Server, Oracle, Snowflake, ClickHouse, SQLite, DuckDB, MongoDB, Salesforce, HubSpot), import schema files (SQL DDL, JSON Schema, OpenAPI, schema JSON/YAML, DBML, Markdown, CSV) alongside them, pick tables, and write descriptions, business names, classifications and tags in the browser editor.
2. **Document with AI**: send the project to Claude, OpenAI, Gemini or a self-hosted model, which describes everything you haven't described yourself. This builds an Excel data dictionary, an editable PowerPoint ER diagram, SQL, DBML and enriched JSON.
3. **Create the ontology**: an OWL 2 ontology (Turtle and RDF/XML) with a class per table, properties per column, key and CRM association, and your governance labels.
4. **Explore it**: open the ontology as an interactive graph in the built-in viewer, one click from the run.

All four run in one FastAPI process on one port. Each part can still be used on its own from the command line or its API.

```
                    RESUL - Schema Manager  (python -m studio serve, port 8080)
 ┌─────────────────────────────────────────────────────────────────────────────────────────┐
 │  /              editor UI ── Sources → Tables → Describe → Generate → Document           │
 │  /v1/...        Schema Extractor API      projects, sources, extraction, descriptions    │
 │  /studio/v1/... documentation runs        project catalog ──► DocGen ──► files + .ttl    │
 │  /docgen/...    Schema DocGen API         any JSON / Markdown / DBML / CSV schema        │
 │  /ontoview/     OntoView viewer           ?project=<id>&run=<id> opens a run's ontology  │
 └─────────────────────────────────────────────────────────────────────────────────────────┘
          one data folder: projects · extracts · runs · LLM cache   (STUDIO_DATA_DIR)
```

## Components

| Package     | Version | What it does                                                                                     | Details                                |
| ----------- | ------- | ------------------------------------------------------------------------------------------------ | -------------------------------------- |
| `extractor` | 1.4.0   | Schema extraction from 11 source types and schema files, multi-source projects, the React editor | [docs/extractor.md](docs/extractor.md) |
| `docgen`    | 1.2.0   | LLM documentation, Excel dictionary, PPT ER diagram, SQL/DBML/JSON, OWL ontology                 | [docs/docgen.md](docs/docgen.md)       |
| `ontoview`  | 1.0.0   | Interactive graph viewer for OWL / RDF / SKOS ontologies (Dash + Cytoscape)                      | [docs/ontoview.md](docs/ontoview.md)   |
| `studio`    | 1.2.0   | The combined service, documentation runs, the unified CLI and the demo CRM APIs                  | this file                              |

## Install

The procedure is the same on every system: check Python, create a virtual environment, install the core packages, install the database drivers, add your settings, then start the service. Only the commands differ.

| Step | What                | Why                                                                                |
| ---- | ------------------- | ---------------------------------------------------------------------------------- |
| 1    | Python 3.10 to 3.13 | 3.12 is the safest choice; every package, including all drivers, has builds for it |
| 2    | Virtual environment | A private `.venv` folder of packages, so nothing mixes with other Python projects  |
| 3    | Core packages       | `requirements.txt`: the service, the editor, DocGen and the ontology viewer        |
| 4    | Database drivers    | `requirements-drivers.txt`: one driver per database type (SQLite needs none)       |
| 5    | Settings            | `.env`: LLM keys, and database passwords referenced by environment variable name   |
| 6    | Start and check     | `python -m studio serve`, then open http://127.0.0.1:8080                          |

Run every command from the `schema-studio` folder (the one with this README).

### macOS (Apple silicon and Intel)

```bash
# 1. Python
cd ~/Downloads/schema-studio                     # wherever you unzipped it; quote paths with spaces: cd ~/"My Folder"/schema-studio
python3 --version                                # 3.10 to 3.13
brew install python@3.12                         # only if Python is missing or too old (needs Homebrew: https://brew.sh)

# 2. Virtual environment
python3 -m venv .venv                            # or, after the brew install: python3.12 -m venv .venv
source .venv/bin/activate                        # the prompt now starts with (.venv)
python -m pip install --upgrade pip

# 3. Core packages
pip install -r requirements.txt

# 4. Database drivers
pip install -r requirements-drivers.txt          # all of them, or only the ones you need (see Database drivers)
python -m studio drivers                         # shows installed / MISSING for each source type

# 5. Settings
cp .env.example .env
open -e .env                                     # add e.g. ANTHROPIC_API_KEY=... and save

# 6. Start
python -m studio serve                           # http://127.0.0.1:8080
```

### Linux (Ubuntu, Debian, Fedora, RHEL and others)

```bash
# 1. Python and the venv module
python3 --version                                # 3.10 to 3.13
sudo apt install python3-venv python3-pip        # Debian / Ubuntu
sudo dnf install python3 python3-pip             # Fedora / RHEL (venv is included)

# 2. Virtual environment
cd ~/schema-studio
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip

# 3. Core packages
pip install -r requirements.txt

# 4. Database drivers
pip install -r requirements-drivers.txt
python -m studio drivers

# 5. Settings
cp .env.example .env
nano .env                                        # or any editor: add your LLM key

# 6. Start
python -m studio serve                           # http://127.0.0.1:8080
python -m studio serve --host 0.0.0.0            # to reach it from other machines (open port 8080 in the firewall)
```

### Windows 10 and 11 (PowerShell)

```powershell
# 1. Python
cd $HOME\Downloads\schema-studio
py --version                                     # 3.10 to 3.13
winget install Python.Python.3.12                # only if missing; or the installer from python.org (tick "Add python.exe to PATH")

# 2. Virtual environment
py -3.12 -m venv .venv                           # or: py -m venv .venv
.\.venv\Scripts\Activate.ps1                     # the prompt now starts with (.venv)
python -m pip install --upgrade pip

# 3. Core packages
pip install -r requirements.txt

# 4. Database drivers
pip install -r requirements-drivers.txt
python -m studio drivers

# 5. Settings
Copy-Item .env.example .env
notepad .env                                     # add your LLM key and save

# 6. Start
python -m studio serve                           # http://127.0.0.1:8080
```

If PowerShell says running scripts is disabled, allow it for your account once with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again. In Command Prompt (cmd.exe) the differences are: activate with `.venv\Scripts\activate.bat`, copy with `copy .env.example .env`.

### Database drivers

Each database type needs its Python driver in the virtual environment. `pip install -r requirements-drivers.txt` installs them all (about 250 MB, mostly Snowflake and DuckDB). To install only what you use, pick from this table. Every driver ships ready-made builds (wheels) for macOS, Linux and Windows on Python 3.10 to 3.13, so normally nothing is compiled and no database client software is needed.

| Source                                             | Package                | Install only this                  | Notes                                                            |
| -------------------------------------------------- | ---------------------- | ---------------------------------- | ---------------------------------------------------------------- |
| PostgreSQL, Redshift, Aurora, AlloyDB, CockroachDB | `psycopg[binary]`      | `pip install "psycopg[binary]"`    | Quote it in every shell; `binary` bundles libpq                  |
| MySQL, MariaDB, Aurora MySQL, TiDB                 | `pymysql`              | `pip install pymysql`              | Pure Python                                                      |
| SQL Server, Azure SQL                              | `pymssql`              | `pip install pymssql`              | Bundles FreeTDS                                                  |
| Oracle                                             | `oracledb`             | `pip install oracledb`             | Thin mode: no Oracle Instant Client needed                       |
| Snowflake                                          | `snowflake-sqlalchemy` | `pip install snowflake-sqlalchemy` | Add `cryptography` for key-pair login                            |
| ClickHouse                                         | `clickhouse-connect`   | `pip install clickhouse-connect`   |                                                                  |
| DuckDB                                             | `duckdb`               | `pip install duckdb`               |                                                                  |
| MongoDB, DocumentDB, Cosmos DB (Mongo API)         | `pymongo`              | `pip install pymongo`              |                                                                  |
| SQLite                                             | built in               | nothing                            |                                                                  |
| Salesforce, HubSpot                                | `httpx` (core)         | nothing                            | Salesforce JWT login also needs `pip install pyjwt cryptography` |

Check the result at any time with `python -m studio drivers`. It lists every source type as installed or MISSING and prints the exact `pip install` command for the missing ones. The editor also marks source types whose driver is missing, with the package to install. Restart the service after installing a driver.

If a driver fails to install, pip is trying to compile it because no ready-made build matches your Python. The quickest fix on every system is a Python 3.12 environment (delete `.venv`, repeat steps 2 to 4 with 3.12). If you must stay on your Python, install the build tools and libraries for your system and run the driver install again:

| System         | Build tools and libraries                                                                                                  |
| -------------- | -------------------------------------------------------------------------------------------------------------------------- |
| macOS          | `xcode-select --install`, plus `brew install libpq freetds` for PostgreSQL and SQL Server                                  |
| Debian, Ubuntu | `sudo apt install build-essential python3-dev libpq-dev freetds-dev libssl-dev libffi-dev`                                 |
| Fedora, RHEL   | `sudo dnf install gcc python3-devel libpq-devel freetds-devel openssl-devel libffi-devel`                                  |
| Windows        | "Desktop development with C++" from Microsoft C++ Build Tools (https://visualstudio.microsoft.com/visual-cpp-build-tools/) |

Database passwords never go in the project files. Either type them in the editor (kept in memory only, so you retype them after a restart), or put them in `.env` (for example `CRM_PG_PASSWORD=...`), then in the source form choose "Environment variable on the server" and enter `CRM_PG_PASSWORD`. The service reads `.env` from the folder you start it in.

### Every time after that

Open a new terminal, go to the `schema-studio` folder, activate the environment, then start the service:

| System             | Activate                       | Start                    |
| ------------------ | ------------------------------ | ------------------------ |
| macOS, Linux       | `source .venv/bin/activate`    | `python -m studio serve` |
| Windows PowerShell | `.\.venv\Scripts\Activate.ps1` | `python -m studio serve` |
| Windows cmd        | `.venv\Scripts\activate.bat`   | `python -m studio serve` |

`deactivate` leaves the environment. Stop the service with Ctrl+C.

### Updating to a new version

Unzip the new version over the old folder (your `.venv`, `.env` and `studio_data` are kept), then with the environment active:

```bash
pip install -r requirements.txt -r requirements-drivers.txt
python -m studio serve
```

### Troubleshooting

| Problem                                          | Fix                                                                                                      |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------------- |
| `ModuleNotFoundError` (e.g. `pydantic_settings`) | The environment isn't active, or step 3 was skipped: activate it, then `pip install -r requirements.txt` |
| The editor says a driver isn't installed         | Step 4: `pip install -r requirements-drivers.txt` (or the one package), then restart the service         |
| `pip install` fails building a package           | No ready-made build for your Python: use Python 3.12, or install the build tools above                   |
| `externally-managed-environment` from pip        | You ran pip outside the environment; activate `.venv` first                                              |
| `zsh: no matches found: psycopg[binary]`         | Quote it: `pip install "psycopg[binary]"`                                                                |
| `address already in use`                         | Another program uses port 8080: `python -m studio serve --port 8090`                                     |
| Anything else odd after an upgrade               | Delete the `.venv` folder and repeat steps 2 to 4                                                        |

### Docker (any system)

Docker Desktop on macOS and Windows, or Docker Engine on Linux, needs no Python on the machine. The image includes every driver; build it with `--build-arg INSTALL_DRIVERS=false` for a smaller image without them.

```bash
cp .env.example .env                             # Windows PowerShell: Copy-Item .env.example .env
docker compose up --build                        # Studio plus sample PostgreSQL, MySQL and MongoDB; http://localhost:8080
```

## Schema files as sources

A project can mix live connections with schema files. Use **Import schema file** on the Sources step (or Add source › Files › Schema file), pick the file, and give it a source name. The file is checked when you import it, stored with the project, and from then on behaves like any database: choose its tables, describe them, generate files, build the ER diagram and document it with AI. Its tables are labelled with the source name in every output, next to tables from the databases.

| Format             | Files            | What is read                                                                                                                                                                                                                                                                                                                       |
| ------------------ | ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| SQL DDL            | `.sql`, `.ddl`   | CREATE SCHEMA / TABLE / VIEW / INDEX, types, NOT NULL, DEFAULT, identity, PRIMARY / UNIQUE / FOREIGN KEY and CHECK, inline and ALTER TABLE constraints, COMMENT clauses and COMMENT ON, view columns; `CHECK (x IN (...))` becomes allowed values                                                                                  |
| JSON Schema        | `.json`, `.yaml` | Each object schema (root, `$defs`, `definitions`) becomes a table; properties, `required`, `description`, `title`, `enum`, `format`; `$ref` to an object with a key becomes a foreign key, an array of `$ref` objects a one-to-many key on the child, nested objects and keyless `$ref` objects flattened columns (`address.city`) |
| OpenAPI / Swagger  | `.json`, `.yaml` | `components.schemas` (or `definitions`), mapped as JSON Schema; the API title names the database                                                                                                                                                                                                                                   |
| Schema JSON / YAML | `.json`, `.yaml` | Output of Schema Extractor (single or multi-source) or DocGen's enriched JSON                                                                                                                                                                                                                                                      |
| DBML               | `.dbml`          | Tables, notes, indexes, refs (dbdiagram.io)                                                                                                                                                                                                                                                                                        |
| Markdown           | `.md`            | Data dictionaries: a heading per table with a pipe table of its columns                                                                                                                                                                                                                                                            |
| CSV                | `.csv`, `.tsv`   | One row per column, headers matched flexibly; or the Schema Extractor descriptions sheet                                                                                                                                                                                                                                           |

The format is detected from the file, or you can choose it. For SQL DDL, pick the dialect the file was written for. Supported dialects: PostgreSQL, MySQL / MariaDB, SQL Server / Azure SQL, Oracle, Snowflake, BigQuery, Redshift, DuckDB, SQLite, ClickHouse, Spark, Databricks, Hive, Trino, Presto / Athena, Teradata and Db2. Generic SQL works for most files. Statements that don't describe structure (GRANT, INSERT, SET, procedures) are skipped, and the import says how many. A statement that can't be read is reported without stopping the rest. Keys to tables that aren't in the file are listed too.

To replace a file, use **Edit** on the source and choose the new file. The descriptions you wrote stay attached to tables and columns with the same names. Files can be up to 20 MB.

On the command line, a schema file is `--source file`:

```bash
python -m studio extract --source file --database examples/studio/loyalty_postgres.sql --dialect postgres --format markdown
python -m studio pipeline --source file --database api.openapi.yaml --provider anthropic --domain "order management" --view
```

In a catalog file, a file source is `{"source_type": "file", "database": "path/to/schema.sql", "options": {"dialect": "postgres"}}`, and `options.format` can force the format. `examples/studio/catalog.json` mixes two databases with a DDL file and an OpenAPI file. Through the API, upload with `POST /v1/projects/{id}/sources/{name}/file` (multipart: `file`, and optionally `format` and `dialect`).

## Starting again and the ER diagram

**Reset sources** (on the Sources step) removes every source in the project, with its connection details, table choices, extracted schema and in-memory secrets, plus the generated files and documentation runs. You choose whether to keep the descriptions, business names and labels you wrote. If you keep them, they reattach automatically when you add the same sources and tables again.

**ER diagram (PPT)** is a button in the top bar of every step once something is extracted. It downloads the whole project as an editable PowerPoint in a few seconds, without an AI model, using your business names and descriptions. The Generate step has the same button with options: columns per table box, suggested (dashed) relationships, and views.

The diagram is made of native PowerPoint objects:
- every table is a group (header and column list) that you can move, resize, recolour or ungroup;
- every relationship is a connector glued to both tables, so dragging a table brings its lines along;
- all text is editable, and table descriptions are in each slide's speaker notes;
- slides: a title slide, an overview of all tables, then detail slides with full column lists, grouped so that related tables share a slide.

![The ER diagram panel on the Generate step](docs/screenshots/er-diagram.png)

![Resetting the sources](docs/screenshots/reset-sources.png)

## The Document step

After extraction, a fifth step, **Document**, appears in the editor:

| Setting          | Meaning                                                                                                                             |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Writer           | Claude, OpenAI, Gemini, a hosted OpenAI-compatible model, or naming rules (offline). Unconfigured providers are shown but disabled. |
| Model            | Override the provider's default model                                                                                               |
| Business context | One line about the business; it markedly improves the descriptions                                                                  |
| Outputs          | Excel dictionary, ER diagram, ontology (.ttl / .owl), SQL DDL, DBML, enriched JSON                                                  |
| More options     | Suggest missing keys (marked inferred), rewrite database comments, ontology prefix and namespace IRI                                |

Each run sends the project's current catalog, including your descriptions and labels, to DocGen. Progress is shown table by table, and you can download each file or all of them as a zip. **Explore ontology** opens the run's ontology in the viewer, which has a link back to the project. Runs are kept on disk (the last 20 per project, set by `STUDIO_KEEP_RUNS`), survive restarts, and are deleted with their project. A run made before later edits is marked "project changed since". Resetting the sources deletes the runs.

![The Document step after a run](docs/screenshots/document-step.png)

![A run's ontology in the viewer](docs/screenshots/ontology-viewer.png)

What the model sees: table and column names, types, keys, associations, picklist values, classifications and the descriptions you wrote. It never sees row data. Descriptions and business names you wrote are marked `curated`; they are sent as context and are never replaced, even with "rewrite database comments" on.

## Command line

| Command                              | Does                                                                   |
| ------------------------------------ | ---------------------------------------------------------------------- |
| `python -m studio serve`             | The whole service (`--host`, `--port`, `--reload`)                     |
| `python -m studio extract ...`       | Schema Extractor CLI: one source, or a catalog of several              |
| `python -m studio document ...`      | Schema DocGen CLI: any schema file to dictionary, diagram and ontology |
| `python -m studio view ...`          | OntoView on its own, for any ontology files                            |
| `python -m studio pipeline ...`      | Extract, document and (with `--view`) explore, in one command          |
| `python -m studio demo-crm --port N` | Fake Salesforce and HubSpot APIs for trying the CRM sources            |

```bash
# one database, end to end, then open the graph
python -m studio pipeline --source sqlite --database examples/studio/hospital.db \
    --provider anthropic --domain "hospital patient management" --author "Mani Gopalaratnam" \
    --out ./hospital_docs --view

# databases and schema files together, from a catalog file
python -m studio pipeline --catalog examples/studio/catalog.json --provider gemini --out ./estate_docs
```

`pipeline` takes the extractor's source options (`--source`, `--database`, `--host`, `--catalog`, `--select`, ...) and these DocGen options: `--provider`, `--model`, `--domain`, `--language`, `--title`, `--author`, `--overwrite`, `--ontology-iri`, `--ontology-prefix`. It writes `schema/` (catalog JSON and Markdown) and `docs/` (everything DocGen makes) under `--out`.

## API

| Method | Path                                               | Purpose                                                         |
| ------ | -------------------------------------------------- | --------------------------------------------------------------- |
| GET    | `/studio/health`                                   | Liveness                                                        |
| GET    | `/studio/v1/info`                                  | Component versions, configured LLM providers, available outputs |
| POST   | `/studio/v1/projects/{id}/document`                | Start a documentation run (`?wait=true` runs it synchronously)  |
| GET    | `/studio/v1/projects/{id}/runs`                    | Runs for a project, newest first                                |
| GET    | `/studio/v1/projects/{id}/runs/{run}`              | Status, progress, summary, files, warnings, viewer link         |
| GET    | `/studio/v1/projects/{id}/runs/{run}/files/{name}` | Download one output                                             |
| GET    | `/studio/v1/projects/{id}/runs/{run}/download`     | Download a run as a zip                                         |
| DELETE | `/studio/v1/projects/{id}/runs/{run}`              | Delete a run                                                    |
| *      | `/v1/...`                                          | Schema Extractor API; OpenAPI at `/docs`                        |
| *      | `/docgen/v1/...`                                   | Schema DocGen API; OpenAPI at `/docgen/docs`                    |
| GET    | `/ontoview/?project={id}&run={run}`                | The viewer, opened on a run's ontology                          |

```bash
curl -s -X POST localhost:8080/studio/v1/projects/3f9c2a1b7d04/document \
  -H 'content-type: application/json' \
  -d '{"provider":"anthropic","domain_hint":"retail bank: cards and CRM","author":"Mani Gopalaratnam"}'
```

The body takes the same fields as DocGen's `options`: `provider`, `model`, `domain_hint`, `language`, `infer_relationships`, `overwrite_existing_descriptions`, `include_views`, `outputs`, `max_columns_per_box`, `ontology_base_iri`, `ontology_prefix`, `title`, `author`.

## Configuration

| Variable                         | Default          | Meaning                                                                |
| -------------------------------- | ---------------- | ---------------------------------------------------------------------- |
| `STUDIO_DATA_DIR`                | `./studio_data`  | Projects, extracts, documentation runs and the LLM cache               |
| `STUDIO_KEEP_RUNS`               | `20`             | Documentation runs kept per project                                    |
| `STUDIO_ONTOLOGY_DIR`            | none             | A folder of ontology files to list in the viewer's "open from folder"  |
| `STUDIO_HOST`, `STUDIO_PORT`     | `127.0.0.1:8080` | Bind address for `serve`                                               |
| `ANTHROPIC_API_KEY` etc.         | none             | LLM provider keys; see [docs/docgen.md](docs/docgen.md)                |
| `SCHEMA_EXTRACTOR_*`, `DOCGEN_*` |                  | Component settings; Studio fills in their folders from the data folder |

Under `STUDIO_DATA_DIR` you will find `projects/`, `extracts/`, `runs/<project>/<run>/`, `docgen/` (the standalone DocGen API's jobs) and `llm_cache/`. Passwords, tokens and client secrets are never written there: they stay in memory, or come from environment variables named in each source.

## Deployment notes

Run one worker per container. Re-entered secrets, project locks and running documentation jobs live in process memory, while everything else is in the data folder, so mount it as a volume. For several replicas, put the documentation runs on a queue (Celery, RQ or Arq) with shared storage, and keep secrets in environment variables or a secrets manager rather than typing them in.

## Tests

With the environment active:

```bash
pip install -r requirements-dev.txt
playwright install chromium        # only for the browser tests; they are skipped otherwise
pytest -q
```

| Suite                   | Covers                                                                                                                                                                                                                           |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `tests/extractor_tests` | SQLite and DuckDB extraction, SQL DDL in six dialects, JSON Schema, OpenAPI and other schema files, file uploads, Salesforce and HubSpot against fake APIs over HTTP, multi-source merging, annotations, the editor in a browser |
| `tests/docgen_tests`    | All input formats, Schema Extractor 1.3.2 catalogs, every LLM provider through a mock transport, Excel / PPT / ontology outputs, the API                                                                                         |
| `tests/ontoview_tests`  | The ontology model, graph elements and details, and the viewer in a browser                                                                                                                                                      |
| `tests/studio_tests`    | The combined service: four-source project to run to downloads to viewer, error cases, the pipeline CLI, the Document step in a browser                                                                                           |
