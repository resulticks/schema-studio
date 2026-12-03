import { useEffect, useState } from "react";
import { api } from "../api";
import { useProject } from "../store";
import type { OutputFile } from "../types";
import { ERDiagramPanel } from "./ERDiagram";

const FORMATS: { id: string; label: string; hint: string }[] = [
  { id: "json", label: "JSON", hint: "Complete schema; Schema DocGen reads it directly" },
  { id: "markdown", label: "Markdown", hint: "Readable data dictionary, fixed-width tables" },
  { id: "sql", label: "SQL DDL", hint: "CREATE statements with descriptions as comments" },
  { id: "dbml", label: "DBML", hint: "Paste into dbdiagram.io for an ER diagram" },
  { id: "yaml", label: "YAML", hint: "Same content as JSON" },
];

const size = (n: number) => (n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`);

export default function GenerateStep({ studio = false }: { studio?: boolean }) {
  const { project, flush, reload, toast } = useProject();
  const [formats, setFormats] = useState<string[]>(project.formats.length ? project.formats : ["json", "markdown"]);
  const [files, setFiles] = useState<OutputFile[]>(project.outputs);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewFmt, setPreviewFmt] = useState("markdown");
  const [preview, setPreview] = useState<string | null>(null);
  const extracted = project.sources.some((s) => s.extracted);

  useEffect(() => {
    if (!extracted) return;
    let live = true;
    setPreview(null);
    flush().then(() => api.preview(project.id, previewFmt)).then((t) => live && setPreview(t))
      .catch((e) => live && setPreview(`Preview failed: ${e.message}`));
    return () => { live = false; };
  }, [previewFmt, project.id, extracted, flush]);

  const generate = async () => {
    setBusy(true); setError(null);
    try {
      await flush();
      const res = await api.generate(project.id, formats);
      setFiles(res.files);
      setWarnings(res.warnings);
      toast(`Generated ${res.files.length} file${res.files.length === 1 ? "" : "s"}`);
      void reload();
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };

  const s = project.summary;
  if (!extracted) return (
    <div className="page"><div className="panel"><div className="empty"><h3>Nothing to generate yet</h3>
      Extract at least one database first.<div style={{ marginTop: 12 }}>
        <a className="btn primary" href={`#/p/${project.id}/tables`}>Choose tables</a></div></div></div></div>
  );
  const pct = (a: number, b: number) => (b ? Math.round((100 * a) / b) : 0);
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Generate</h1>
          <p>One set of files covering every extracted database, with your descriptions, names and edits applied.
            Excluded tables and columns are left out.</p>
        </div>
      </div>
      <div className="panel">
        <div className="panel-body stat-line">
          <div><b>{project.sources.filter((x) => x.extracted).length}</b><span className="small muted">databases</span></div>
          <div><b>{s.objects}</b><span className="small muted">tables and views</span></div>
          <div><b>{pct(s.objects_described, s.objects)}%</b><span className="small muted">tables described</span></div>
          <div><b>{pct(s.columns_described, s.columns)}%</b><span className="small muted">columns described</span></div>
          {s.columns_described < s.columns && <div style={{ alignSelf: "center" }}>
            <a href={`#/p/${project.id}/describe`}>Describe the remaining {s.columns - s.columns_described} columns</a></div>}
        </div>
      </div>
      <div className="panel">
        <div className="panel-head"><h2>Formats</h2></div>
        <div className="panel-body">
          <div className="formats">
            {FORMATS.map((f) => (
              <label key={f.id} title={f.hint}>
                <input type="checkbox" checked={formats.includes(f.id)}
                  onChange={(e) => setFormats(e.target.checked ? [...formats, f.id] : formats.filter((x) => x !== f.id))} />
                {f.label}
              </label>
            ))}
          </div>
          <div className="small muted" style={{ marginTop: 8 }}>
            {FORMATS.filter((f) => formats.includes(f.id)).map((f) => `${f.label}: ${f.hint}`).join(". ")}
          </div>
          <div className="row" style={{ marginTop: 14 }}>
            <button className="btn primary" onClick={generate} disabled={busy || !formats.length}>{busy ? "Generating…" : "Generate files"}</button>
            {error && <span className="notice error">{error}</span>}
          </div>
        </div>
        {files.length > 0 && <>
          {files.map((f) => (
            <div className="file-row" key={f.filename}>
              <span className="badge">{FORMATS.find((x) => x.id === f.format)?.label ?? f.format}</span>
              <span className="mono small" style={{ wordBreak: "break-all" }}>{f.filename}</span>
              <span className="small muted">{size(f.size_bytes)}</span>
              <a className="btn sm" href={f.download_url} download>Download</a>
            </div>
          ))}
          <div className="file-row"><span /><span /><span />
            <a className="btn sm primary" href={`/v1/projects/${project.id}/download`}>Download all (.zip)</a></div>
        </>}
        {warnings.length > 0 && <div className="panel-body"><div className="notice warn">{warnings.map((w) => <div key={w}>{w}</div>)}</div></div>}
      </div>
      {studio && <ERDiagramPanel />}
      <div className="panel">
        <div className="panel-head">
          <h2>Preview</h2>
          <span className="spacer" />
          <select className="select" style={{ width: 160 }} value={previewFmt} onChange={(e) => setPreviewFmt(e.target.value)} aria-label="Preview format">
            {FORMATS.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
          </select>
        </div>
        <pre className="preview" aria-label="Preview">{preview ?? "Rendering…"}</pre>
      </div>
    </div>
  );
}
