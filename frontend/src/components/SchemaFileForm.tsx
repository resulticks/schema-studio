import { useState } from "react";
import { api } from "../api";
import { useProject } from "../store";
import type { SourceState } from "../types";
import Modal from "./Modal";

const DIALECT_LABELS: Record<string, string> = {
  postgres: "PostgreSQL", mysql: "MySQL / MariaDB", tsql: "SQL Server / Azure SQL", oracle: "Oracle",
  snowflake: "Snowflake", bigquery: "BigQuery", redshift: "Redshift", duckdb: "DuckDB", sqlite: "SQLite",
  clickhouse: "ClickHouse", spark: "Spark SQL", databricks: "Databricks", hive: "Hive", trino: "Trino",
  presto: "Presto / Athena", teradata: "Teradata", db2: "Db2",
};
const fileName = (path?: string | null) => (path ?? "").split(/[\\/]/).pop() ?? "";
const stemName = (file: string) => file.replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_.-]+/g, "_").replace(/^[^A-Za-z0-9]+/, "").slice(0, 63);

/** Add or replace a source read from a schema file: SQL DDL, JSON Schema / OpenAPI, schema JSON or YAML, DBML,
 * Markdown or CSV. It then behaves like any database: choose tables, describe, generate, document. */
export default function SchemaFileForm({ existing, onClose, onBack }:
  { existing?: SourceState; onClose: () => void; onBack?: () => void }) {
  const { project, meta, replace, toast } = useProject();
  const sf = meta.schema_files;
  const c0 = existing?.spec.connection;
  const [name, setName] = useState(existing?.spec.name ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [format, setFormat] = useState(c0?.options?.format ?? "auto");
  const [dialect, setDialect] = useState(c0?.options?.dialect ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ filename: string; format: string; tables: number; warnings: string[] } | null>(null);
  const nameOk = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$/.test(name);
  const taken = !existing && !result && project.sources.some((s) => s.spec.name === name);
  const isSql = format === "sql" || (format === "auto" && /\.(sql|ddl)$/i.test(file?.name ?? fileName(c0?.database)));

  const pick = (f: File | null) => {
    setFile(f); setResult(null); setError(null);
    if (f && !existing && !name) setName(stemName(f.name) || "schema");
  };

  const save = async () => {
    setBusy(true); setError(null);
    try {
      if (file) {
        const res = await api.uploadSchemaFile(project.id, name, file, format, isSql ? dialect : "");
        replace(res);
        setResult(res.file);
        toast(`${existing ? "Replaced" : "Added"} ${name}: ${res.file.tables} tables and views from ${res.file.filename}`);
        if (!res.file.warnings.length) onClose();
      } else if (existing && c0) {           // format or dialect changed, same file
        replace(await api.putSource(project.id, name, { ...c0, options: { ...(format !== "auto" ? { format } : {}),
          ...(isSql && dialect ? { dialect } : {}) } }, existing.spec.options));
        toast(`Saved ${name}`);
        onClose();
      }
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };

  return (
    <Modal wide title={existing ? `Edit ${existing.spec.name}` : "Import a schema file"} onClose={onClose} footer={<>
      {onBack && <button className="btn" onClick={onBack}>Back to source types</button>}
      <span className="spacer" />
      <button className="btn" onClick={onClose}>{result ? "Close" : "Cancel"}</button>
      {!result && <button className="btn primary" onClick={save}
        disabled={busy || !nameOk || taken || (!file && !existing)}>
        {busy ? "Reading…" : existing ? (file ? "Replace file" : "Save") : "Import file"}</button>}
    </>}>
      <p className="muted" style={{ marginTop: 0 }}>
        Bring in a schema you have as a file rather than a live connection. It is read once, stored with the project,
        and then works like any database: choose tables, describe them, generate files and document with AI.
      </p>
      <label className="field">
        <span>File</span>
        <input className="input" type="file" accept={sf?.accept} aria-label="Schema file"
          onChange={(e) => pick(e.target.files?.[0] ?? null)} />
        <span className="hint">{existing && !file ? <>Current file: <span className="mono">{fileName(c0?.database)}</span>. Choose a new one to replace it. </> : null}
          SQL DDL (.sql, .ddl), JSON Schema or OpenAPI (.json, .yaml), schema JSON or YAML from Schema Extractor or DocGen,
          DBML (.dbml), Markdown data dictionaries (.md) and column CSVs (.csv). Up to 20 MB.</span>
      </label>
      <div className="grid2" style={{ alignItems: "start" }}>
        <label className="field">
          <span>Format</span>
          <select className="select" value={format} onChange={(e) => { setFormat(e.target.value); setResult(null); }} aria-label="File format">
            {Object.entries(sf?.formats ?? { auto: "Detect from the file" }).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="field">
          <span>SQL dialect</span>
          <select className="select" value={dialect} onChange={(e) => setDialect(e.target.value)} disabled={!isSql} aria-label="SQL dialect">
            <option value="">Generic SQL</option>
            {(sf?.sql_dialects ?? []).map((d) => <option key={d} value={d}>{DIALECT_LABELS[d] ?? d}</option>)}
          </select>
          <span className="hint">{isSql ? "The database the DDL was written for; generic works for most files." : "Only used for SQL DDL."}</span>
        </label>
      </div>
      <label className="field">
        <span>Source name</span>
        <input className="input mono" value={name} disabled={!!existing || !!result} onChange={(e) => setName(e.target.value)}
          placeholder="e.g. crm_ddl" aria-invalid={!!name && (!nameOk || taken)} />
        <span className="hint">{taken ? "A source with this name already exists in the project."
          : result ? "Added to the project." : "Labels this file's tables in every output; can't be changed later."}</span>
      </label>
      {error && <div className="notice error" style={{ whiteSpace: "pre-wrap" }}>{error}</div>}
      {result && <div className="notice warn">
        Read {result.tables} tables and views from <span className="mono">{result.filename}</span> ({result.format}), with notes:
        <ul className="tight">{result.warnings.map((w) => <li key={w}>{w}</li>)}</ul></div>}
    </Modal>
  );
}
