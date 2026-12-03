import { useEffect, useState } from "react";
import { api } from "../api";
import { coveragePct } from "../store";
import type { Meta, StudioInfo, Summary } from "../types";

export default function Projects({ meta, studio }: { meta: Meta; studio: StudioInfo | null }) {
  const [list, setList] = useState<Summary[] | null>(null);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = () => api.projects().then(setList).catch((e) => setError(e.message));
  useEffect(() => { void load(); }, []);

  const create = async () => {
    if (!name.trim()) return;
    setCreating(true);
    try {
      const p = await api.createProject(name.trim());
      window.location.hash = `#/p/${p.id}/sources`;
    } catch (e) {
      setError((e as Error).message);
      setCreating(false);
    }
  };

  return (
    <div className="shell">
      <header className="topbar"><span className="brand">{studio ? studio.product : "Schema Extractor"}</span>
        <span className="crumb">v{studio ? studio.version : meta.version}</span>
        {studio && <><span className="spacer" /><a className="small" href="/ontoview/" target="_blank" rel="noreferrer">Ontology viewer</a></>}</header>
      <main className="main">
        <div className="projects">
          <h1>Projects</h1>
          <p className="muted" style={{ marginTop: 4 }}>
            A project holds the databases you extract from, the tables you pick, and the descriptions you write for them.
            {studio && " Document it with AI to get a data dictionary, an ER diagram and an ontology you can explore."}
          </p>
          <form className="row" style={{ marginTop: 18 }} onSubmit={(e) => { e.preventDefault(); void create(); }}>
            <input className="input" style={{ maxWidth: 360 }} placeholder="Project name, e.g. Demo Group hospital data"
              value={name} onChange={(e) => setName(e.target.value)} aria-label="New project name" />
            <button className="btn primary" disabled={!name.trim() || creating}>Create project</button>
          </form>
          {error && <div className="notice error" style={{ marginTop: 12 }}>{error}</div>}
          <div className="panel project-list">
            {list === null ? <div className="empty">Loading…</div> : list.length === 0 ? (
              <div className="empty"><h3>No projects yet</h3>Create one above, then add the databases to document.</div>
            ) : list.map((p) => {
              const pct = coveragePct(p);
              return (
                <a key={p.id} className="project-row" href={`#/p/${p.id}/sources`}>
                  <div>
                    <div style={{ fontWeight: 500 }}>{p.name}</div>
                    <div className="small muted">
                      {p.sources} source{p.sources === 1 ? "" : "s"}, {p.objects} tables and views, {p.columns} columns
                    </div>
                  </div>
                  <div className="hide-sm">
                    <div className="small muted" style={{ marginBottom: 4 }}>{p.columns ? `${pct}% of columns described` : "Not extracted yet"}</div>
                    <div className="meter"><i style={{ width: `${pct}%` }} /></div>
                  </div>
                  <div className="small muted hide-sm">{new Date(p.updated_at).toLocaleDateString()}</div>
                  <button className="btn ghost sm danger" onClick={async (e) => {
                    e.preventDefault();
                    if (!confirm(`Delete project "${p.name}"? Its descriptions are deleted too.`)) return;
                    await api.deleteProject(p.id);
                    void load();
                  }}>Delete</button>
                </a>
              );
            })}
          </div>
        </div>
      </main>
    </div>
  );
}
