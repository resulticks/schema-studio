import { useState } from "react";
import { api } from "../api";
import { useProject } from "../store";
import type { SourceState } from "../types";
import Modal from "./Modal";
import SchemaFileForm from "./SchemaFileForm";
import SourceForm, { typeLabel } from "./SourceForm";

export function describeConnection(s: SourceState) {
  const c = s.spec.connection;
  if (c.source_type === "sqlite" || c.source_type === "duckdb") return c.database ?? "";
  if (c.source_type === "salesforce") return `${c.host ?? ""} · ${c.auth_method ?? "client_credentials"}${c.client_id ? " · " + c.client_id.slice(0, 12) + "…" : ""}`;
  if (c.source_type === "file") {
    const fmt = c.options?.format && c.options.format !== "auto" ? c.options.format : "";
    return [(c.database ?? "").split(/[\\/]/).pop(), fmt, c.options?.dialect].filter(Boolean).join(" · ");
  }
  if (c.source_type === "hubspot") return `${c.host || "api.hubapi.com"} · private app token`;
  if (c.url) return c.url;
  const host = c.source_type === "snowflake" ? c.account : `${c.host ?? ""}${c.port ? ":" + c.port : ""}`;
  return `${c.username ? c.username + "@" : ""}${host}${c.database ? "/" + c.database : ""}`;
}

export default function SourcesStep() {
  const { project, replace, toast } = useProject();
  const [form, setForm] = useState<SourceState | "new" | null>(project.sources.length ? null : "new");
  const [resetting, setResetting] = useState(false);
  const [importing, setImporting] = useState(false);

  const remove = async (s: SourceState) => {
    const keyed = Object.keys(project.annotations).filter((k) => k.split("\u001f")[0] === s.spec.name).length;
    if (!confirm(`Remove ${s.spec.name}?` + (keyed ? ` Its ${keyed} descriptions and edits are kept, in case you add it back.` : ""))) return;
    replace(await api.deleteSource(project.id, s.spec.name));
    toast(`Removed ${s.spec.name}`);
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Sources</h1>
          <p>The databases, warehouses and CRM systems this project documents. Each is extracted separately and labelled with its source name in the outputs.</p>
        </div>
        <span className="spacer" />
        {project.sources.length > 0 && <button className="btn danger" onClick={() => setResetting(true)}>Reset sources</button>}
        <button className="btn" onClick={() => setImporting(true)}>Import schema file</button>
        <button className="btn primary" onClick={() => setForm("new")}>Add source</button>
      </div>
      {importing && <SchemaFileForm onClose={() => setImporting(false)} />}
      {resetting && <ResetDialog onClose={() => setResetting(false)} />}
      <div className="panel">
        {project.sources.length === 0 ? (
          <div className="empty"><h3>No sources yet</h3>Add one to start. You can mix types, for example a DuckDB file, Snowflake, Salesforce and a SQL DDL or JSON Schema file.</div>
        ) : project.sources.map((s) => {
          const tables = s.spec.options.tables;
          return (
            <div className="source-row" key={s.spec.name}>
              <div>
                <div className="row">
                  <span className="source-name">{s.spec.name}</span>
                  <span className="badge">{typeLabel(s.spec.connection.source_type)}</span>
                  <span className={`status ${s.status}`}>{s.status === "extracted" ? `Extracted ${new Date(s.extracted_at!).toLocaleString()}`
                    : s.status === "failed" ? "Extraction failed" : "Not extracted yet"}</span>
                </div>
                <div className="mono small muted" style={{ marginTop: 4, wordBreak: "break-all" }}>{describeConnection(s)}</div>
                <div className="small muted" style={{ marginTop: 2 }}>
                  {tables ? `${tables.length} selected` : ["salesforce", "hubspot"].includes(s.spec.connection.source_type) ? "Default objects" : "All tables"}
                  {[s.spec.connection.password_env, s.spec.connection.token_env, s.spec.connection.client_secret_env].filter(Boolean)
                    .map((e) => ` · secret from $${e}`).join("")}
                  {s.secret_required && !s.credentials_in_memory ? " · credentials needed again before extracting" : ""}
                </div>
                {s.error && <div className="notice error" style={{ marginTop: 8 }}>{s.error}</div>}
              </div>
              <div className="row" style={{ alignSelf: "start" }}>
                <a className="btn sm" href={`#/p/${project.id}/tables`}>Choose tables</a>
                <button className="btn sm" onClick={() => setForm(s)}>Edit</button>
                <button className="btn sm ghost danger" onClick={() => remove(s)}>Remove</button>
              </div>
            </div>
          );
        })}
      </div>
      {project.sources.length > 0 && (
        <div className="row" style={{ marginTop: 16 }}>
          <span className="spacer" />
          <a className="btn primary" href={`#/p/${project.id}/tables`}>Next: choose tables</a>
        </div>
      )}
      {form && <SourceForm existing={form === "new" ? undefined : form} onClose={() => setForm(null)} />}
    </div>
  );
}

function ResetDialog({ onClose }: { onClose: () => void }) {
  const { project, replace, toast } = useProject();
  const [keep, setKeep] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const n = project.sources.length;
  const notes = Object.keys(project.annotations).length;
  const go = async () => {
    setBusy(true); setError(null);
    try {
      replace(await api.resetProject(project.id, keep));
      toast("Sources reset. Add a source to start again.");
      onClose();
      window.location.hash = `#/p/${project.id}/sources`;
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };
  return (
    <Modal title="Reset sources and start again?" onClose={onClose} footer={<>
      <button className="btn" onClick={onClose}>Cancel</button>
      <button className="btn primary danger-fill" onClick={go} disabled={busy}>{busy ? "Resetting…" : `Reset ${n} source${n === 1 ? "" : "s"}`}</button>
    </>}>
      <p style={{ marginTop: 0 }}>This removes from <b>{project.name}</b>:</p>
      <ul className="tight">
        <li>all {n} source{n === 1 ? "" : "s"}, with their connection details, table choices and extracted schemas</li>
        <li>passwords and tokens held in memory for them</li>
        <li>generated schema files and documentation runs</li>
      </ul>
      <label className="check" style={{ marginTop: 6 }}>
        <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
        Keep the descriptions, names and labels I wrote{notes ? ` (${notes})` : ""}
      </label>
      <p className="small muted">{keep
        ? "They reattach automatically when you add the same sources and tables again."
        : "They are deleted too. This can't be undone."}</p>
      {error && <div className="notice error">{error}</div>}
    </Modal>
  );
}
