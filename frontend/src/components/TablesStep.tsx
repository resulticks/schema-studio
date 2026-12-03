import { useEffect, useMemo, useState } from "react";
import { ApiError, api } from "../api";
import { useProject } from "../store";
import type { Credentials, Discovery, SourceState } from "../types";
import Modal from "./Modal";
import { isSaas, typeLabel } from "./SourceForm";

const SECRET_LABELS: Record<string, string> = { password: "Password", token: "Token", client_secret: "Client secret", url: "Password" };
type Need = { source: string; fields: string[] };

const qual = (ns: string | null, name: string) => (ns ? `${ns}.${name}` : name);

/** Ask again for secrets the server no longer holds (they are never saved). */
export function PasswordPrompt({ needs, onSubmit, onClose }:
  { needs: Need[]; onSubmit: (creds: Record<string, Credentials>) => void; onClose: () => void }) {
  const [values, setValues] = useState<Record<string, Credentials>>({});
  const fieldsOf = (n: Need) => [...new Set((n.fields.length ? n.fields : ["password"]).map((f) => (f === "url" ? "password" : f)))];
  const complete = needs.every((n) => fieldsOf(n).every((f) => values[n.source]?.[f as keyof Credentials]));
  return (
    <Modal title="Credentials needed" onClose={onClose} footer={<>
      <button className="btn" onClick={onClose}>Cancel</button>
      <button className="btn primary" disabled={!complete} onClick={() => onSubmit(values)}>Continue</button>
    </>}>
      <p className="muted">Secrets are kept in memory only, so they're needed again after the service restarts.</p>
      {needs.flatMap((n, i) => fieldsOf(n).map((f, j) => (
        <label className="field" key={`${n.source}-${f}`}>
          <span>{SECRET_LABELS[f] ?? f} for <span className="mono">{n.source}</span></span>
          <input className="input" type="password" autoFocus={i === 0 && j === 0} autoComplete="off"
            value={values[n.source]?.[f as keyof Credentials] ?? ""}
            onChange={(e) => setValues({ ...values, [n.source]: { ...values[n.source], [f]: e.target.value } })} />
        </label>
      )))}
    </Modal>
  );
}

export const needsOf = (s: SourceState): Need => ({ source: s.spec.name, fields: s.secret_fields ?? [] });

function SourceTables({ source, onSelectionChange, selection }:
  { source: SourceState; selection: Set<string> | null; onSelectionChange: (s: Set<string> | null) => void }) {
  const { project, replace } = useProject();
  const [disc, setDisc] = useState<Discovery | null>(source.discovery);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needPw, setNeedPw] = useState(false);
  const [filter, setFilter] = useState("");

  const load = async (creds?: Credentials) => {
    setBusy(true); setError(null);
    try {
      setDisc(await api.discover(project.id, source.spec.name, creds));
      if (creds) replace(await api.project(project.id));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setNeedPw(true);
      else setError((e as Error).message);
    }
    setBusy(false);
  };
  useEffect(() => { if (!source.discovery) void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const all = useMemo(() => disc?.namespaces.flatMap((ns) => ns.objects.map((o) => qual(ns.name, o.name))) ?? [], [disc]);
  const defaults = useMemo(() => new Set(disc?.namespaces.flatMap((ns) => ns.objects
    .filter((o) => o.selected_by_default !== false).map((o) => qual(ns.name, o.name))) ?? []), [disc]);
  const chosen = selection ?? defaults;
  useEffect(() => {      // CRM sources list hundreds of objects but select a sensible set by default
    if (selection === null && disc && defaults.size < all.length) onSelectionChange(new Set(defaults));
  }, [disc]); // eslint-disable-line react-hooks/exhaustive-deps
  const saas = isSaas(source.spec.connection.source_type);
  const q = filter.trim().toLowerCase();
  const toggle = (names: string[], on: boolean) => {
    const next = new Set(chosen);
    names.forEach((n) => (on ? next.add(n) : next.delete(n)));
    onSelectionChange(next.size === all.length && all.length > 0 ? null : next);
  };

  return (
    <div className="panel">
      <div className="panel-head">
        <span className="source-name">{source.spec.name}</span>
        <span className="badge">{typeLabel(source.spec.connection.source_type)}</span>
        {disc && <span className="small muted">{chosen.size} of {all.length} selected</span>}
        <span className="spacer" />
        {disc && all.length > 8 && <input className="input" style={{ width: 200 }} placeholder="Filter tables"
          value={filter} onChange={(e) => setFilter(e.target.value)} aria-label={`Filter ${source.spec.name} tables`} />}
        {disc && <>{saas && <button className="btn sm" onClick={() => onSelectionChange(new Set(defaults))}>Defaults</button>}
          <button className="btn sm" onClick={() => toggle(all, true)}>All</button>
          <button className="btn sm" onClick={() => toggle(all, false)}>None</button></>}
        <button className="btn sm" onClick={() => load()} disabled={busy}>{busy ? "Listing…" : disc ? "Refresh list" : "List tables"}</button>
      </div>
      {error && <div className="panel-body"><div className="notice error">{error}</div></div>}
      {!disc && !error && <div className="empty">{busy ? "Listing tables…" : "Not listed yet."}</div>}
      {disc && disc.namespaces.map((ns) => {
        const objs = ns.objects.filter((o) => !q || o.name.toLowerCase().includes(q) || (o.label ?? "").toLowerCase().includes(q)
          || (ns.name ?? "").toLowerCase().includes(q));
        if (!objs.length) return null;
        const names = objs.map((o) => qual(ns.name, o.name));
        const on = names.filter((n) => chosen.has(n)).length;
        return (
          <div className="sel-ns" key={ns.name ?? "_"}>
            <div className="sel-ns-head">
              <label className="check">
                <input type="checkbox" checked={on === names.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < names.length; }}
                  onChange={(e) => toggle(names, e.target.checked)} />
                <span>{saas ? "Objects" : <>Schema <span className="mono">{ns.name ?? "(default)"}</span></>}</span>
              </label>
              <span className="small muted">{on} of {names.length}</span>
            </div>
            <div className="sel-list">
              {objs.map((o) => {
                const n = qual(ns.name, o.name);
                return (
                  <label className="sel-item" key={n} title={n}>
                    <input type="checkbox" checked={chosen.has(n)} onChange={(e) => toggle([n], e.target.checked)} />
                    <span className="mono">{o.name}</span>
                    {o.label && o.label !== o.name && <span className="lbl">{o.label}</span>}
                    {o.kind === "custom_object" && <span className="badge custom">custom</span>}
                    {(o.kind === "view" || o.kind === "materialized_view") && <span className="badge view">{o.kind === "materialized_view" ? "mat. view" : "view"}</span>}
                  </label>
                );
              })}
            </div>
          </div>
        );
      })}
      {disc && all.length === 0 && <div className="empty">No tables or views found.</div>}
      {needPw && <PasswordPrompt needs={[needsOf(source)]} onClose={() => setNeedPw(false)}
        onSubmit={(c) => { setNeedPw(false); void load(c[source.spec.name]); }} />}
    </div>
  );
}

export default function TablesStep() {
  const { project, replace, toast } = useProject();
  const [sel, setSel] = useState<Record<string, Set<string> | null>>(() =>
    Object.fromEntries(project.sources.map((s) => [s.spec.name, s.spec.options.tables ? new Set(s.spec.options.tables) : null])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needPw, setNeedPw] = useState<Need[] | null>(null);

  const changed = project.sources.some((s) => {
    const a = s.spec.options.tables, b = sel[s.spec.name];
    if (!a || !b) return !a !== !b;
    return a.length !== b.size || a.some((x) => !b.has(x));
  });
  const empty = project.sources.filter((s) => sel[s.spec.name]?.size === 0).map((s) => s.spec.name);

  const run = async (creds?: Record<string, Credentials>) => {
    setBusy(true); setError(null);
    try {
      for (const s of project.sources) {
        const v = sel[s.spec.name];
        await api.setSelection(project.id, s.spec.name, v ? [...v] : null);
      }
      const names = project.sources.filter((s) => sel[s.spec.name]?.size !== 0).map((s) => s.spec.name);
      const p = await api.extract(project.id, names, creds);
      replace(p);
      const missing = p.sources.filter((s) => s.needs_credentials).map(needsOf);
      const failed = p.sources.filter((s) => s.error && !s.needs_credentials);
      if (missing.length) setNeedPw(missing);
      else if (failed.length) setError(failed.map((s) => `${s.spec.name}: ${s.error}`).join("\n"));
      else {
        toast(`Extracted ${p.summary.objects} tables and views, ${p.summary.columns} columns`);
        window.location.hash = `#/p/${project.id}/describe`;
      }
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };

  if (!project.sources.length) return (
    <div className="page"><div className="panel"><div className="empty"><h3>Add a database first</h3>
      <a className="btn primary" href={`#/p/${project.id}/sources`}>Go to sources</a></div></div></div>
  );
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Tables</h1>
          <p>Pick the tables, views and CRM objects to document in each source, then extract their columns and keys.
            Extracting again later keeps every description you've written.</p>
        </div>
        <span className="spacer" />
        <button className="btn primary" onClick={() => run()} disabled={busy || empty.length === project.sources.length}>
          {busy ? "Extracting…" : changed ? "Save selection and extract" : "Extract"}</button>
      </div>
      {error && <div className="notice error" style={{ marginBottom: 12, whiteSpace: "pre-wrap" }}>{error}</div>}
      {empty.length > 0 && <div className="notice warn" style={{ marginBottom: 12 }}>
        Nothing selected in {empty.join(", ")}; {empty.length === 1 ? "it is" : "they are"} skipped.</div>}
      {project.sources.map((s) => (
        <SourceTables key={s.spec.name} source={s} selection={sel[s.spec.name]}
          onSelectionChange={(v) => setSel((prev) => ({ ...prev, [s.spec.name]: v }))} />
      ))}
      {needPw && <PasswordPrompt needs={needPw} onClose={() => setNeedPw(null)}
        onSubmit={(c) => { setNeedPw(null); void run(c); }} />}
    </div>
  );
}
