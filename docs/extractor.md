> Part of **RESUL - Schema Manager**: see the [main README](../README.md), including **Install** for setting up the virtual environment on macOS, Linux and Windows. Run the commands below from the package root with the environment active.

# Schema Extractor Service

A FastAPI microservice that connects to one or many databases, warehouses and CRM systems, reads their structure, lets you describe and adjust what it found, and writes schema files. Every source is normalized into one canonical model, so the output looks the same whether it came from PostgreSQL, Snowflake, DuckDB or MongoDB.

New in v1.3:

- **Salesforce and HubSpot** as sources, next to databases and warehouses: objects, fields, labels, lookups, picklists, admin-written descriptions and HubSpot associations, through their APIs.
- **Snowflake logins used in enterprises:** key pair, SSO in a browser and OAuth token, in addition to password.
- **Every secret** (password, token, client secret) can be typed in (kept in memory only) or read from an environment variable on the server.

New in v1.2:

- **Several databases and tables in one run.** A catalog lists any number of sources (mixed types are fine), each with its own table selection. The result is one combined schema, with every schema labelled by its source.
- **An editor in the browser (React).** Add databases, pick tables, describe and edit tables, views and columns, then generate the files. Edits are saved as you type and survive re-extraction.
- **Descriptions everywhere.** Descriptions, business names, classifications and tags for every table, view and column are written into every output format, using each SQL dialect's own comment syntax.

| Source                                                                | How it's read                                                              | Driver                         |
| --------------------------------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------ |
| PostgreSQL, MySQL, MariaDB, SQL Server, Oracle, Snowflake, ClickHouse | SQLAlchemy 2.x reflection (bulk `get_multi_*` calls, per-table fallback)   | see `requirements-drivers.txt` |
| SQLite                                                                | SQLAlchemy, opened in read-only URI mode                                   | built in                       |
| DuckDB                                                                | Native catalog functions (`duckdb_columns()`, `duckdb_constraints()`, ...) | `duckdb`                       |
| MongoDB                                                               | Document sampling with `$sample`, nested paths flattened                   | `pymongo`                      |
| Salesforce                                                            | REST describe API + Tooling API for descriptions                           | built in (`httpx`)             |
| HubSpot                                                               | CRM v3 properties and schemas, v4 association labels                       | built in (`httpx`)             |

Captured per table: columns (native and generic type, nullability, default, identity/computed, comments), primary key, foreign keys with ON DELETE/UPDATE, indexes, unique and check constraints. Views and materialized views come with their columns, comments and, optionally, their definitions.

Output formats: `json` (canonical; Schema DocGen reads it directly), `yaml`, `sql` (DDL in each source's dialect), `markdown` (data dictionary with fixed-width tables), `dbml` (paste into dbdiagram.io for an ER diagram).

## Schema files

Besides live connections, a source can be a schema file: SQL DDL in 17 dialects, JSON Schema, OpenAPI, schema JSON/YAML, DBML, Markdown or CSV (`source_type: "file"`). See **Schema files as sources** in the [main README](../README.md) for the formats, the mapping rules, the editor and the command line.

## Run

```bash
pip install -r requirements.txt -r requirements-drivers.txt
python -m studio serve --port 8080      # editor at http://localhost:8080, API docs at /docs

# or
docker compose up --build
```

The built editor ships in `extractor/static`, so Node is only needed to change it:

```bash
cd frontend && npm install
npm run dev        # http://localhost:5173 with hot reload, proxying the API on :8080
npm run build      # rebuilds extractor/static
```

## The editor

| Step     | What you do                                                                                                                                      |
| -------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| Sources  | Add each database: type, connection details or URL, and a short source name. "Test connection" lists what it can see.                            |
| Tables   | Tick the tables and views to document in each source (per schema, with a filter), then extract.                                                  |
| Describe | Per table or view: business name, classification, tags, description, include/exclude. Per column the same, plus type, nullable and PK overrides. |
| Generate | Pick formats, preview any format live, download the files one by one or as a zip.                                                                |

Details that matter in daily use:

- **Coverage:** each table in the list shows how many of its columns are described. Rows with no description have an amber edge, and the "Needs description" filter and "Next to describe" button take you to what's left.
- **Database comments** are shown under each column and used as the description until you write one; "Copy database comments" turns them into editable descriptions.
- **Fill empty business names** suggests names from physical names (`adm_dt` → "Admission Date"); you can edit any of them.
- **Excluding** a table, view or column removes it from every output, together with keys and indexes that depend on it.
- **Re-extracting** keeps every edit, because edits are stored separately from the extracted structure. Edits for tables that are no longer selected are kept and come back if you select them again.
- **Export CSV / Import CSV** round-trips all descriptions through a spreadsheet; see below.

## CRM and warehouse sources

### Salesforce

1. In Setup, create a connected app (or External Client App) with OAuth enabled and the `api` scope.
2. For the recommended **client credentials** login, enable the client credentials flow and pick a run-as user who can read the objects you want documented.
3. Add a Salesforce source with your My Domain (`acme.my.salesforce.com`; sandboxes look like `acme--uat.sandbox.my.salesforce.com`), the consumer key and the consumer secret (or `client_secret_env`).

| Login method (`auth_method`) | Needs                                                         | Notes                                                    |
| ---------------------------- | ------------------------------------------------------------- | -------------------------------------------------------- |
| `client_credentials`         | consumer key, consumer secret                                 | Recommended for a service                                |
| `jwt`                        | consumer key, username, private key file on the server        | Nothing secret is entered; the certificate is on the app |
| `refresh_token`              | consumer key, refresh token (+ secret if the app requires it) |                                                          |
| `token`                      | an access token, e.g. from `sf org display`                   | Tokens expire; suits one-off runs                        |
| `password`                   | consumer key and secret, username, password + security token  | Salesforce is phasing this flow out                      |

How Salesforce maps onto the schema:

| Salesforce                                | Schema Extractor                                                                                    |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Queryable sObject                         | Table in schema `sobjects`; label as business name                                                  |
| Field                                     | Column: API name, native type (`string(255)`, `currency(18,2)`, `picklist`), label as business name |
| Field description / help text             | Column comment (the admin's description wins; help text kept in `extras`)                           |
| Object description                        | Table comment                                                                                       |
| Lookup / master-detail                    | Foreign key to `Id` of each selected target object (polymorphic lookups get one per target)         |
| Picklist values                           | `extras.allowed_values` (active values), shown in Markdown and the editor                           |
| Formula, external id, unique, auto-number | `extras.formula`, indexes, `autoincrement`                                                          |

Share, History, Feed and change-event objects are left out. Without a selection, the core CRM objects (Account, Contact, Lead, Opportunity, Case, Campaign, Product2, Quote, Task, User and so on) and all custom objects are extracted. Descriptions come from the Tooling API, which needs "View Setup and Configuration"; without it you get a warning and everything else still works. Options: `api_version` (default `v62.0`) and `field_descriptions=false`.

### HubSpot

Create a private app (Settings › Integrations › Private apps) with read scopes for the objects you need, for example `crm.objects.contacts.read`, `crm.objects.companies.read` and `crm.objects.deals.read`, plus `crm.schemas.custom.read` for custom objects. Add a HubSpot source with its access token (or `token_env`).

| HubSpot                     | Schema Extractor                                                                                                                       |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| Object (standard or custom) | Table in schema `crm`; plural label as business name                                                                                   |
| Property                    | Column: internal name, type and field type (`enumeration (select)`), label as business name, description as comment, group in `extras` |
| Dropdown options            | `extras.allowed_values`                                                                                                                |
| `hs_object_id`              | Primary key                                                                                                                            |
| Association types           | `relationships` (many-to-many, with their labels): Markdown "Associations", DBML `<>` refs                                             |

Contacts, companies, deals, tickets, products, line items and custom objects are selected by default; engagements (calls, emails, meetings, notes, tasks), quotes and commerce objects can be ticked. Objects the token can't read are skipped with a warning naming the missing scope.

### Snowflake

| Login method (`auth_method`) | Needs                                                                                   |
| ---------------------------- | --------------------------------------------------------------------------------------- |
| `password`                   | user, password                                                                          |
| `keypair`                    | user, private key file on the server, passphrase (in `password`) if encrypted           |
| `externalbrowser`            | user; opens a browser for SSO on the machine running the service, so only for local use |
| `oauth`                      | OAuth access token (in `token`)                                                         |

Warehouse and role go in the form's fields (or `options.warehouse` / `options.role`). Comments on tables, views and columns are read as descriptions.

### SQL output for CRM sources

For Salesforce and HubSpot, the SQL file contains ANSI `CREATE TABLE` statements with mapped types (`VARCHAR(18)` for ids, `DECIMAL(p,s)` for currency, `TIMESTAMP`, `BOOLEAN`), with each column's native type and description in a comment. This is useful as a starting point for warehouse landing tables.

## Several databases in one run

From the API or CLI, a catalog lists the sources:

```json
{
  "name": "demo_group",
  "sources": [
    {"name": "demo_hospital", "connection": {"source_type": "duckdb", "database": "/data/demo_hospital.duckdb"},
     "options": {"tables": ["main.patients", "main.admissions"]}},
    {"name": "crm", "connection": {"source_type": "postgresql", "host": "db.internal", "database": "crm",
                                   "username": "schema_reader", "password_env": "CRM_PG_PASSWORD"},
     "options": {"include_schemas": ["public", "sales"]}},
    {"name": "erp", "connection": {"source_type": "mysql", "host": "erp.internal", "username": "ro",
                                   "password_env": "ERP_PW"},
     "databases": ["finance", "inventory"]}
  ],
  "annotations": {},
  "formats": ["json", "markdown", "sql"]
}
```

| Option                         | Meaning                                                                                                            |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------ |
| `options.tables`               | Exact tables/views: `"schema.table"` or a bare `"table"` (any schema). Case-insensitive. Only these are extracted. |
| `options.include_schemas` etc. | Glob filters, as in v1.1 (`include_schemas`, `exclude_schemas`, `include_tables`, `exclude_tables`)                |
| `databases`                    | Several databases on one server; expands to sources named `<name>_<database>`                                      |
| `annotations`                  | Edits keyed by source, schema, table and column (the editor writes these for you)                                  |
| `continue_on_error`            | Default `true`: a failing source is reported in `warnings` and the others are still extracted                      |

With more than one source, schemas are named `<source>.<schema>` (for example `demo_hospital.main`) so identical names in different databases never collide. Each schema also records its `source` and original `schema_name`, and `sources` lists each database's type and version. Sources are extracted in parallel.

## Descriptions and edits

| Field            | Tables and views | Columns | Where it appears                                                                                                  |
| ---------------- | ---------------- | ------- | ----------------------------------------------------------------------------------------------------------------- |
| `description`    | yes              | yes     | Every format; falls back to the database comment                                                                  |
| `business_name`  | yes              | yes     | JSON, YAML, Markdown, DBML notes, SQL comment line                                                                |
| `classification` | yes              | yes     | JSON, YAML, Markdown, DBML notes, SQL comment line (suggested list includes PII, Confidential, Financial, Health) |
| `tags`           | yes              | yes     | JSON, YAML, Markdown, DBML notes, SQL comment line                                                                |
| `include`        | yes              | yes     | `false` removes the object everywhere                                                                             |
| `data_type`      | no               | yes     | Replaces the extracted type; the original is kept in `extras.extracted_data_type`                                 |
| `nullable`       | no               | yes     | Overrides nullability                                                                                             |
| `primary_key`    | no               | yes     | Adds the column to, or removes it from, the primary key                                                           |

How descriptions are written into the SQL DDL:

| Dialect                               | Syntax                                                             |
| ------------------------------------- | ------------------------------------------------------------------ |
| PostgreSQL, Oracle, Snowflake, DuckDB | `COMMENT ON TABLE / VIEW / COLUMN ... IS '...'`                    |
| MySQL, MariaDB                        | Inline `COMMENT '...'` on columns and `COMMENT='...'` on the table |
| SQL Server                            | `EXEC sp_addextendedproperty N'MS_Description', ...`               |
| SQLite, ClickHouse                    | SQL comments above the table and next to each column               |

### Descriptions spreadsheet

Export a CSV with one row per table, view and column, fill it in (Excel shows Tamil, Thai and Chinese correctly, as the file is UTF-8 with a BOM), and import it back. Blank cells leave existing values alone, `include` = `N` excludes, and `tags` are separated by semicolons. Rows that match nothing, or match more than one object, are reported with their line numbers.

| Column                                                              | Edited on import                                                                  |
| ------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| `source`, `schema`, `table`, `column`, `object_type`                | no (identify the row; `source` and `schema` may be blank when the name is unique) |
| `data_type`, `source_comment`                                       | no (for reference)                                                                |
| `business_name`, `description`, `classification`, `tags`, `include` | yes                                                                               |

## API

| Method               | Path                                                  | Purpose                                                                |
| -------------------- | ----------------------------------------------------- | ---------------------------------------------------------------------- |
| GET                  | `/health`                                             | Liveness                                                               |
| GET                  | `/v1/meta`                                            | Version, classifications, formats, installed drivers                   |
| GET                  | `/v1/sources`                                         | Supported sources and which drivers are installed                      |
| POST                 | `/v1/discover`                                        | Test a connection and list schemas, tables and views (no columns)      |
| POST                 | `/v1/extract`                                         | Single source, as in v1.1                                              |
| POST                 | `/v1/extract/download?format=json`                    | Single source, streamed back without storing                           |
| POST                 | `/v1/catalog/extract`                                 | Several sources plus annotations, one set of files (no project needed) |
| GET                  | `/v1/schemas`, `/v1/schemas/{filename}`               | List or download files written by the two extract endpoints            |
| GET / POST           | `/v1/projects`                                        | List or create editor projects                                         |
| GET / PATCH / DELETE | `/v1/projects/{id}`                                   | Read, rename or delete a project                                       |
| PUT / DELETE         | `/v1/projects/{id}/sources/{name}`                    | Add, update or remove a source                                         |
| POST                 | `/v1/projects/{id}/sources/{name}/discover`           | List a source's tables (401 if its password must be entered again)     |
| PUT                  | `/v1/projects/{id}/sources/{name}/selection`          | Set the tables to extract (`null` = all)                               |
| POST                 | `/v1/projects/{id}/extract`                           | Extract some or all sources; edits are kept                            |
| PATCH                | `/v1/projects/{id}/annotations`                       | Save edits: `{"changes": {key: annotation or null}}`                   |
| GET / POST           | `/v1/projects/{id}/descriptions.csv`, `/descriptions` | Export / import the descriptions spreadsheet                           |
| GET                  | `/v1/projects/{id}/preview?format=markdown`           | Render any format without writing files                                |
| POST                 | `/v1/projects/{id}/generate`                          | Write the files; then `/files/{name}` or `/download` (zip)             |

## CLI (batch / CI)

```bash
# one database, as before; --select picks exact tables
python -m studio extract --source duckdb --database ./demo_hospital.duckdb --select main.patients --format markdown

# several sources (databases, Snowflake, Salesforce, HubSpot) from a catalog file
python -m studio extract --catalog examples/extractor/catalog.json --format json --format markdown --format sql

# descriptions round trip
python -m studio extract --catalog examples/extractor/catalog.json --export-descriptions descriptions.csv
python -m studio extract --catalog examples/extractor/catalog.json --descriptions descriptions.csv --format markdown
```

## Configuration (env vars)

| Variable                             | Default           | Meaning                                                  |
| ------------------------------------ | ----------------- | -------------------------------------------------------- |
| `SCHEMA_EXTRACTOR_OUTPUT_DIR`        | `./schema_output` | Files from `/v1/extract` and `/v1/catalog/extract`       |
| `SCHEMA_EXTRACTOR_DATA_DIR`          | `./schema_data`   | Editor projects and their generated files                |
| `SCHEMA_EXTRACTOR_SERVE_UI`          | `true`            | Serve the editor at `/` when `extractor/static` exists   |
| `SCHEMA_EXTRACTOR_FILE_DB_ROOT`      | unset             | If set, SQLite/DuckDB paths must be under this directory |
| `SCHEMA_EXTRACTOR_MONGO_SAMPLE_SIZE` | `500`             | Default documents sampled per collection                 |
| `SCHEMA_EXTRACTOR_MONGO_TIMEOUT_MS`  | `10000`           | Mongo server selection timeout                           |
| `SCHEMA_EXTRACTOR_MONGO_MAX_DEPTH`   | `8`               | Max nesting depth to flatten                             |
| `SCHEMA_EXTRACTOR_LOG_LEVEL`         | `INFO`            | Log level                                                |

## Security notes

- **Secrets are never written to disk.** A password, token or client secret typed into the editor, or a password embedded in a URL, is held in the server's memory and removed from the saved project (URLs are kept as `user:***@host`). After a restart the editor asks for exactly the secrets each source needs. Use `password_env`, `token_env` or `client_secret_env` to avoid re-entering: the server reads the variable when it connects.
- Use read-only access for CRM sources too: a Salesforce run-as user or HubSpot private app with read scopes only. The connectors only read metadata (describe, properties, schemas), never records.
- Passwords and URLs are scrubbed from error messages, warnings and API responses.
- Use a read-only database account. The service only runs catalog queries; SQLite and DuckDB files are opened read-only.
- Set `SCHEMA_EXTRACTOR_FILE_DB_ROOT` in shared deployments, otherwise anyone using the editor can point it at any SQLite/DuckDB file the server can read.
- The service has no login of its own. Put it behind your gateway or a reverse proxy with authentication before sharing it.
- Run a single worker (as the Dockerfile does): re-entered passwords and project locks live in process memory.

## Extending

Add a source by subclassing `BaseExtractor` (`extract()` returns a `DatabaseSchema`, `discover()` lists objects) and registering it in `app/extractors/__init__.py`. Add a format by writing a renderer in `app/writers.py` and adding it to `OutputFormat`.

## Tests

```bash
pip install -r requirements-dev.txt
playwright install chromium     # only for the browser test; it is skipped otherwise
pytest -q
```

The tests cover:
- extraction from real SQLite and DuckDB databases, exact table selection and discovery;
- Salesforce (every login method, lookups, picklists, descriptions, filtering, retry on 429, bad credentials) and HubSpot (custom objects, properties, associations, missing scopes) against fake APIs served over real HTTP, plus Snowflake key-pair, SSO and OAuth settings;
- multi-source merging, including a failing source and same-named tables in different databases;
- annotations: descriptions, exclusions, type, nullable and primary-key overrides;
- descriptions in each SQL dialect, Markdown and DBML, and the CSV round trip with ambiguous and unmatched rows;
- the projects API end to end, and that passwords never reach disk or API responses;
- the editor in a real browser: adding two databases, choosing tables, describing, reloading, generating and downloading; and adding Salesforce and HubSpot through the form, default object selection, and their labels, picklists and associations in the editor and outputs.

To try the CRM sources without real accounts, run the fake APIs in a second terminal (`python -m studio demo-crm --port 8765`; leave it running) and add a Salesforce source with host `http://127.0.0.1:8765`, consumer key `demo-client` and secret `demo-secret`, or a HubSpot source with token `pat-demo` and, under Advanced, API base URL `http://127.0.0.1:8765`.
