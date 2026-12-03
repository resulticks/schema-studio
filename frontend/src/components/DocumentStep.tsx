import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useProject } from "../store";
import type { DocumentRequest, Run, StudioInfo } from "../types";

const PROVIDERS: Record<string, string> = {
  heuristic: "Naming rules (offline)",
  anthropic: "Claude (Anthropic)",
  openai: "OpenAI",
  gemini: "Gemini",
  hosted: "Hosted model (OpenAI-compatible)",
};
const OUTPUTS: { id: string; label: string; hint: string }[] = [
  { id: "xlsx", label: "Excel dictionary", hint: "Tables, columns, keys and associations, with review columns" },
  { id: "pptx", label: "ER diagram", hint: "Editable PowerPoint; drag a table and its lines follow" },
  { id: "ttl", label: "Ontology (.ttl)", hint: "OWL 2 in Turtle; opens in the viewer" },
  { id: "owl", label: "Ontology (.owl)", hint: "Same graph as RDF/XML, for Protégé" },
  { id: "sql", label: "SQL DDL", hint: "CREATE statements with descriptions" },
  { id: "dbml", label: "DBML", hint: "For dbdiagram.io" },
  { id: "json", label: "Enriched JSON", hint: "The documented schema, machine-readable" },
];
const PREF_KEY = "studio.document.prefs";

const size = (n: number) => (n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`);
const when = (iso: string) => new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function loadPrefs(): Partial<DocumentRequest> {
  try { return JSON.parse(localStorage.getItem(PREF_KEY) || "{}"); } catch { return {}; }
}

export default function DocumentStep({ studio }: { studio: StudioInfo }) {
  const { project, flush, toast } = useProject();
  const configured = studio.providers.filter((p) => p.configured).map((p) => p.provider);
  const prefs = loadPrefs();
  const [req, setReq] = useState<DocumentRequest>({
    provider: prefs.provider && configured.includes(prefs.provider) ? prefs.provider
      : configured.find((p) => p !== "heuristic") ?? "heuristic",
    model: prefs.model ?? "",
    domain_hint: prefs.domain_hint ?? project.description ?? "",
    language: prefs.language ?? "English",
    overwrite_existing_descriptions: false,
    infer_relationships: true,
    outputs: prefs.outputs ?? studio.outputs,
    author: prefs.author ?? "",
    title: "",
  });
  const [runs, setRuns] = useState<Run[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);
  const extracted = project.sources.some((s) => s.extracted);
  const set = <K extends keyof DocumentRequest>(k: K, v: DocumentRequest[K]) => setReq((r) => ({ ...r, [k]: v }));

  const refresh = useCallback(async () => {
    try { setRuns(await api.runs(project.id)); } catch (e) { setError((e as Error).message); }
  }, [project.id]);
  useEffect(() => { void refresh(); }, [refresh]);

  const active = runs.find((r) => r.status === "queued" || r.status === "running");
  useEffect(() => {          // poll while a run is going
    if (!active) return;
    timer.current = window.setTimeout(async () => {
      const r = await api.run(project.id, active.run_id).catch(() => null);
      if (r && r.status !== active.status && r.status === "completed") toast("Documentation ready");
      if (r && r.status === "failed") setError(r.error);
      void refresh();
    }, 1200);
    return () => { if (timer.current) window.clearTimeout(timer.current); };
  }, [active, project.id, refresh, toast]);

  const start = async () => {
    setBusy(true); setError(null);
    try {
      await flush();
      const body = { ...req, model: req.model?.trim() || null, domain_hint: req.domain_hint?.trim() || null,
        author: req.author?.trim() || null, title: req.title?.trim() || null };
      try { localStorage.setItem(PREF_KEY, JSON.stringify({ provider: body.provider, model: body.model,
        domain_hint: body.domain_hint, language: body.language, outputs: body.outputs, author: body.author })); } catch { /* private window */ }
      await api.document(project.id, body);
      await refresh();
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };

  const remove = async (r: Run) => {
    try { await api.deleteRun(project.id, r.run_id); await refresh(); } catch (e) { setError((e as Error).message); }
  };

  if (!extracted) return (
    <div className="page"><div className="panel"><div className="empty"><h3>Nothing to document yet</h3>
      Extract at least one source first.<div style={{ marginTop: 12 }}>
        <a className="btn primary" href={`#/p/${project.id}/tables`}>Choose tables</a></div></div></div></div>
  );
  const s = project.summary;
  const provider = studio.providers.find((p) => p.provider === req.provider);
  const latest = runs.find((r) => r.status === "completed");
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Document</h1>
          <p>Write business names and descriptions for everything you haven't described, then build the Excel data
            dictionary, an editable ER diagram and an OWL ontology you can explore as a graph.
            Descriptions you wrote are kept as they are.</p>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>Settings</h2>
          <span className="spacer" />
          <span className="small muted">{s.objects} tables and views · {s.columns_described} of {s.columns} columns described by you</span>
        </div>
        <div className="panel-body">
          <div className="grid3">
            <label className="field">
              <span>Writer</span>
              <select className="select" value={req.provider} onChange={(e) => set("provider", e.target.value)} aria-label="Writer">
                {studio.providers.map((p) => (
                  <option key={p.provider} value={p.provider} disabled={!p.configured}>
                    {PROVIDERS[p.provider] ?? p.provider}{p.configured ? "" : " — not configured"}</option>
                ))}
              </select>
              <span className="hint">{req.provider === "heuristic"
                ? "Names and descriptions from naming rules; no data leaves the server."
                : "Only table and column names, types, keys and your descriptions are sent; never row data."}</span>
            </label>
            <label className="field">
              <span>Model</span>
              <input className="input mono" value={req.model ?? ""} onChange={(e) => set("model", e.target.value)}
                disabled={req.provider === "heuristic"} placeholder={provider?.default_model ?? "default"} />
            </label>
            <label className="field">
              <span>Language</span>
              <input className="input" value={req.language} onChange={(e) => set("language", e.target.value)} />
            </label>
          </div>
          <label className="field">
            <span>Business context</span>
            <input className="input" value={req.domain_hint ?? ""} onChange={(e) => set("domain_hint", e.target.value)}
              placeholder="e.g. hospital patient management, credit cards and CRM for a retail bank" />
            <span className="hint">One line about the business. It markedly improves the descriptions.</span>
          </label>
          <div className="grid2">
            <label className="field"><span>Title (optional)</span>
              <input className="input" value={req.title ?? ""} onChange={(e) => set("title", e.target.value)} placeholder={`Data Dictionary — ${project.name}`} /></label>
            <label className="field"><span>Prepared by (optional)</span>
              <input className="input" value={req.author ?? ""} onChange={(e) => set("author", e.target.value)} /></label>
          </div>
          <div className="field"><span>Outputs</span>
            <div className="formats">
              {OUTPUTS.filter((o) => studio.outputs.includes(o.id)).map((o) => (
                <label key={o.id} title={o.hint}>
                  <input type="checkbox" checked={req.outputs.includes(o.id)}
                    onChange={(e) => set("outputs", e.target.checked ? [...req.outputs, o.id] : req.outputs.filter((x) => x !== o.id))} />
                  {o.label}
                </label>
              ))}
            </div>
          </div>
          <details>
            <summary className="small">More options</summary>
            <div style={{ marginTop: 10 }}>
              <label className="check"><input type="checkbox" checked={req.infer_relationships}
                onChange={(e) => set("infer_relationships", e.target.checked)} /> Suggest missing keys and relationships (marked as inferred)</label>
              <label className="check"><input type="checkbox" checked={req.overwrite_existing_descriptions}
                onChange={(e) => set("overwrite_existing_descriptions", e.target.checked)} /> Rewrite comments that came from the databases (your own descriptions are never changed)</label>
              <div className="grid2" style={{ marginTop: 8 }}>
                <label className="field"><span>Ontology prefix</span>
                  <input className="input mono" value={req.ontology_prefix ?? ""} onChange={(e) => set("ontology_prefix", e.target.value || null)} placeholder="from the project name" /></label>
                <label className="field"><span>Ontology namespace IRI</span>
                  <input className="input mono" value={req.ontology_base_iri ?? ""} onChange={(e) => set("ontology_base_iri", e.target.value || null)} placeholder="https://ontology.example.com/crm#" /></label>
              </div>
            </div>
          </details>
          <div className="row" style={{ marginTop: 14 }}>
            <button className="btn primary" onClick={start} disabled={busy || !!active || !req.outputs.length}>
              {active ? "Documenting…" : busy ? "Starting…" : latest ? "Document again" : "Document"}</button>
            {error && <span className="notice error" style={{ whiteSpace: "pre-wrap" }}>{error}</span>}
          </div>
        </div>
      </div>

      {runs.length === 0 ? null : runs.map((r, i) => <RunPanel key={r.run_id} run={r} latest={i === 0} stale={r.project_version !== null && r.project_version < project.version} onDelete={() => remove(r)} />)}
    </div>
  );
}

function RunPanel({ run, latest, stale, onDelete }: { run: Run; latest: boolean; stale: boolean; onDelete: () => void }) {
  const p = run.progress;
  const pct = p.tables_total ? Math.round((100 * (p.tables_done ?? 0)) / p.tables_total) : 0;
  const going = run.status === "queued" || run.status === "running";
  const writer = PROVIDERS[run.options.provider ?? "heuristic"] ?? run.options.provider;
  const [open, setOpen] = useState(latest);
  return (
    <div className="panel">
      <div className="panel-head" style={{ cursor: "pointer" }} onClick={() => setOpen(!open)}>
        <h2>{when(run.created_at)}</h2>
        <span className={`badge ${run.status === "completed" ? "done" : run.status === "failed" ? "todo" : ""}`}>
          {going ? (p.tables_total ? `${p.tables_done} of ${p.tables_total} tables` : "starting") : run.status}</span>
        <span className="small muted">{writer}{run.model ? ` · ${run.model}` : ""}</span>
        {stale && run.status === "completed" && <span className="small muted">project changed since</span>}
        <span className="spacer" />
        {run.viewer_url && <a className="btn sm primary" href={run.viewer_url} target="_blank" rel="noreferrer"
          onClick={(e) => e.stopPropagation()}>Explore ontology</a>}
        {run.files.length > 0 && <a className="btn sm" onClick={(e) => e.stopPropagation()}
          href={`/studio/v1/projects/${run.project_id}/runs/${run.run_id}/download`}>Download all</a>}
        {!going && <button className="btn sm" onClick={(e) => { e.stopPropagation(); onDelete(); }} aria-label="Delete run">Delete</button>}
      </div>
      {going && <div className="panel-body"><div className="bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <span style={{ width: `${Math.max(pct, 3)}%` }} /></div></div>}
      {open && run.status === "failed" && <div className="panel-body"><div className="notice error">{run.error}</div></div>}
      {open && run.status === "completed" && <>
        <div className="panel-body stat-line">
          <div><b>{run.summary.tables}</b><span className="small muted">tables and views</span></div>
          <div><b>{run.summary.columns}</b><span className="small muted">columns</span></div>
          <div><b>{run.summary.foreign_keys_declared}</b><span className="small muted">declared keys</span></div>
          <div><b>{run.summary.foreign_keys_inferred}</b><span className="small muted">suggested keys</span></div>
          {run.summary.associations > 0 && <div><b>{run.summary.associations}</b><span className="small muted">associations</span></div>}
        </div>
        {run.files.map((f) => (
          <div className="file-row kind" key={f.filename}>
            <span className="badge">{f.kind}</span>
            <span className="mono small" style={{ wordBreak: "break-all" }}>{f.filename}</span>
            <span className="small muted">{size(f.size_bytes)}</span>
            <a className="btn sm" href={f.download_url} download>Download</a>
          </div>
        ))}
        {run.warnings.length > 0 && <div className="panel-body"><div className="notice warn">{run.warnings.map((w) => <div key={w}>{w}</div>)}</div></div>}
      </>}
    </div>
  );
}
