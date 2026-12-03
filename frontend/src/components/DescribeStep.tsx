import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { columnCoverage, described, fkMap, hasText, humanize, isEdited, key, objects, type ObjRow } from "../model";
import { useProject } from "../store";
import type { Annotation, Column } from "../types";
import Modal from "./Modal";
import { typeLabel } from "./SourceForm";

type Filter = "all" | "todo" | "edited" | "excluded";

function AutoTextarea({ value, onChange, className, ...rest }:
  { value: string; onChange: (v: string) => void; className?: string } & Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, "onChange" | "value">) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight + 2, 320)}px`;
  }, [value]);
  return <textarea ref={ref} rows={1} className={`textarea ${className ?? ""}`} value={value}
    onChange={(e) => onChange(e.target.value)} {...rest} />;
}

function TagsInput({ tags, onChange, label }: { tags: string[]; onChange: (t: string[]) => void; label: string }) {
  const [text, setText] = useState(tags.join(", "));
  const last = useRef(tags.join(", "));
  useEffect(() => {                       // follow external changes (other object, import) but not our own typing
    const incoming = tags.join(", ");
    if (incoming !== last.current) { setText(incoming); last.current = incoming; }
  }, [tags]);
  return <input className={`input ${tags.length ? "edited" : ""}`} value={text} aria-label={label} placeholder="tag, tag"
    onChange={(e) => {
      setText(e.target.value);
      const parsed = e.target.value.split(/[,;]/).map((t) => t.trim()).filter(Boolean);
      last.current = parsed.join(", ");
      onChange(parsed);
    }} />;
}

function Tree({ rows, selected, onSelect, filter, query }:
  { rows: ObjRow[]; selected: string | null; onSelect: (k: string) => void; filter: Filter; query: string }) {
  const { annotations } = useProject();
  const q = query.trim().toLowerCase();
  const visible = rows.filter((r) => {
    const a = annotations[r.key];
    if (q && !r.obj.name.toLowerCase().includes(q) && !(a?.business_name ?? "").toLowerCase().includes(q)
        && !r.obj.columns.some((c) => c.name.toLowerCase().includes(q))) return false;
    if (filter === "excluded") return a?.include === false;
    if (filter === "edited") return isEdited(a) || r.obj.columns.some((c) => isEdited(annotations[key(r.source, r.namespace, r.obj.name, c.name)]));
    if (filter === "todo") {
      if (a?.include === false) return false;
      const cov = columnCoverage(r, annotations);
      return !described(a, r.obj.comment) || cov.done < cov.total;
    }
    return true;
  });
  let group = "";
  return (
    <div className="tree-list" role="listbox" aria-label="Tables and views">
      {visible.length === 0 && <div className="empty small">{rows.length ? "Nothing matches." : "Nothing extracted yet."}</div>}
      {visible.map((r) => {
        const g = `${r.source}\u0000${r.namespace ?? ""}`;
        const head = g !== group ? (group = g, (
          <div className="tree-group" key={`g-${g}`}>
            <span className="mono">{r.source}</span>{r.namespace && <span>/ <span className="mono">{r.namespace}</span></span>}
          </div>)) : null;
        const a = annotations[r.key];
        const cov = columnCoverage(r, annotations);
        const tableDone = described(a, r.obj.comment);
        const pct = cov.total ? (100 * cov.done) / cov.total : 0;
        return [head, (
          <button key={r.key} role="option" aria-selected={selected === r.key}
            className={`tree-item ${selected === r.key ? "active" : ""} ${a?.include === false ? "excluded" : ""}`}
            onClick={() => onSelect(r.key)} title={a?.business_name || r.obj.name}>
            <span className="name">{r.obj.name}</span>
            <span className="count">{r.kind === "view" ? "view · " : ""}{cov.done}/{cov.total}</span>
            <span className="meter" aria-hidden><i className={tableDone ? "" : "part"} style={{ width: `${tableDone ? pct : Math.max(pct, 4)}%` }} /></span>
          </button>)];
      })}
    </div>
  );
}

function ColumnRow({ row, col, pkSet, fks, structure }:
  { row: ObjRow; col: Column; pkSet: Set<string>; fks: Record<string, string>; structure: boolean }) {
  const { annotations, setAnnotation, meta } = useProject();
  const k = key(row.source, row.namespace, row.obj.name, col.name);
  const a: Annotation = annotations[k] ?? {};
  const set = (patch: Partial<Annotation>) => setAnnotation(k, { ...a, ...patch });
  const excluded = a.include === false;
  const isPk = a.primary_key ?? pkSet.has(col.name);
  const todo = !excluded && !described(a, col.comment);
  return (
    <tr className={`${todo ? "todo" : ""} ${excluded ? "excluded" : ""}`}>
      <td className="c-inc"><input type="checkbox" checked={!excluded} aria-label={`Include ${col.name}`}
        onChange={(e) => set({ include: e.target.checked })} /></td>
      <td className="c-name">
        <div className="colname">{col.name}</div>
        <div className="coltype">{a.data_type ? <><s>{col.data_type}</s> {a.data_type}</> : col.data_type}{col.nullable ? "" : " · not null"}</div>
        {col.comment && <div className="db-note" title="Description stored in the source">{col.comment}</div>}
        {Array.isArray(col.extras?.allowed_values) && (col.extras!.allowed_values as string[]).length > 0 && (
          <div className="values" title={(col.extras!.allowed_values as string[]).join(", ")}>
            Values: {(col.extras!.allowed_values as string[]).slice(0, 5).join(", ")}
            {(col.extras!.allowed_values as string[]).length > 5 ? `, +${(col.extras!.allowed_values as string[]).length - 5}` : ""}</div>)}
        {(isPk || fks[col.name]) && <div className="keys">
          {isPk && <span className="key">PK</span>}
          {fks[col.name] && <span className="key fk" title={`References ${fks[col.name]}`}>FK → {fks[col.name]}</span>}
        </div>}
      </td>
      <td className="c-bn"><input className={`input ${hasText(a.business_name) ? "edited" : ""}`} value={a.business_name ?? ""}
        placeholder={col.business_name || humanize(col.name)} aria-label={`Business name for ${col.name}`} onChange={(e) => set({ business_name: e.target.value })} /></td>
      <td className="c-desc">
        <AutoTextarea className={hasText(a.description) ? "edited" : ""} value={a.description ?? ""}
          placeholder={col.comment ? "Uses the database comment unless you write one" : "Describe this column"}
          aria-label={`Description for ${col.name}`} onChange={(v) => set({ description: v })} />
      </td>
      <td className="c-cls"><input className={`input ${hasText(a.classification) ? "edited" : ""}`} list="classifications"
        value={a.classification ?? ""} aria-label={`Classification for ${col.name}`} onChange={(e) => set({ classification: e.target.value })}
        placeholder={meta.classifications[0] ? "—" : ""} /></td>
      <td className="c-tags"><TagsInput tags={a.tags ?? []} label={`Tags for ${col.name}`} onChange={(t) => set({ tags: t })} /></td>
      {structure && <>
        <td className="c-type"><input className={`input mono ${hasText(a.data_type) ? "edited" : ""}`} value={a.data_type ?? ""}
          placeholder={col.data_type} aria-label={`Type override for ${col.name}`} onChange={(e) => set({ data_type: e.target.value })} /></td>
        <td className="c-null"><select className={`select ${a.nullable != null ? "edited" : ""}`} aria-label={`Nullable override for ${col.name}`}
          value={a.nullable == null ? "" : a.nullable ? "yes" : "no"}
          onChange={(e) => set({ nullable: e.target.value === "" ? null : e.target.value === "yes" })}>
          <option value="">{col.nullable ? "yes" : "no"}</option><option value="yes">yes</option><option value="no">no</option>
        </select></td>
        {row.kind === "table" && <td className="c-pk"><input type="checkbox" checked={isPk} aria-label={`Primary key ${col.name}`}
          onChange={(e) => set({ primary_key: e.target.checked === pkSet.has(col.name) ? null : e.target.checked })} /></td>}
      </>}
    </tr>
  );
}

function ObjectEditor({ row, onNext, hasNext }: { row: ObjRow; onNext: () => void; hasNext: boolean }) {
  const { annotations, setAnnotation, setMany } = useProject();
  const [structure, setStructure] = useState(false);
  const a: Annotation = annotations[row.key] ?? {};
  const set = (patch: Partial<Annotation>) => setAnnotation(row.key, { ...a, ...patch });
  const pkSet = useMemo(() => new Set(row.obj.primary_key ?? []), [row]);
  const fks = useMemo(() => fkMap(row.obj), [row]);
  const colKeys = row.obj.columns.map((c) => key(row.source, row.namespace, row.obj.name, c.name));
  const edits = [row.key, ...colKeys].filter((k) => isEdited(annotations[k])).length;
  const cov = columnCoverage(row, annotations);

  const suggestNames = () => {
    const changes: Record<string, Annotation> = {};
    if (!hasText(a.business_name)) changes[row.key] = { ...a, business_name: row.obj.business_name || humanize(row.obj.name) };
    row.obj.columns.forEach((c, i) => {
      const ca = annotations[colKeys[i]] ?? {};
      if (!hasText(ca.business_name)) changes[colKeys[i]] = { ...ca, business_name: c.business_name || humanize(c.name) };
    });
    setMany(changes);
  };
  const useComments = () => {
    const changes: Record<string, Annotation> = {};
    if (!hasText(a.description) && row.obj.comment) changes[row.key] = { ...a, description: row.obj.comment };
    row.obj.columns.forEach((c, i) => {
      const ca = annotations[colKeys[i]] ?? {};
      if (!hasText(ca.description) && c.comment) changes[colKeys[i]] = { ...ca, description: c.comment };
    });
    setMany(changes);
  };
  const clearAll = () => {
    if (!confirm(`Clear all ${edits} edits on ${row.obj.name}?`)) return;
    setMany(Object.fromEntries([row.key, ...colKeys].map((k) => [k, null])));
  };
  const hasComments = !!row.obj.comment || row.obj.columns.some((c) => c.comment);

  return (
    <div className="editor-inner">
      <div className="obj-head">
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="obj-title">{row.obj.name}</div>
          <div className="obj-meta">
            <span className={`badge ${row.kind === "view" ? "view" : ""}`}>{row.kind === "view" ? (row.obj.materialized ? "Materialized view" : "View") : "Table"}</span>
            <span>Source <span className="mono">{row.source}</span> ({typeLabel(row.sourceType)})</span>
            {row.namespace && <span>Schema <span className="mono">{row.namespace}</span></span>}
            <span>{cov.done} of {cov.total} columns described</span>
            {edits > 0 && <span className="badge edit">{edits} edited</span>}
          </div>
        </div>
        <label className="check"><input type="checkbox" checked={a.include !== false}
          onChange={(e) => set({ include: e.target.checked })} /> Include in outputs</label>
        <button className="btn" onClick={onNext} disabled={!hasNext}>Next to describe</button>
      </div>

      <div className="obj-fields">
        <label className="field"><span>Business name</span>
          <input className={`input ${hasText(a.business_name) ? "edited" : ""}`} value={a.business_name ?? ""}
            placeholder={row.obj.business_name || humanize(row.obj.name)} onChange={(e) => set({ business_name: e.target.value })} /></label>
        <label className="field"><span>Classification</span>
          <input className={`input ${hasText(a.classification) ? "edited" : ""}`} list="classifications" value={a.classification ?? ""}
            onChange={(e) => set({ classification: e.target.value })} placeholder="e.g. Confidential" /></label>
        <label className="field"><span>Tags</span>
          <TagsInput tags={a.tags ?? []} label="Table tags" onChange={(t) => set({ tags: t })} /></label>
      </div>
      <label className="field obj-desc">
        <span>Description</span>
        <AutoTextarea className={hasText(a.description) ? "edited" : ""} value={a.description ?? ""}
          placeholder={`What one row of ${row.obj.name} represents, where it comes from and who uses it`}
          onChange={(v) => set({ description: v })} />
      </label>
      {(row.obj.relationships?.length ?? 0) > 0 && (
        <p className="rels">Associated with {row.obj.relationships!.map((r) => r.target_table + (r.labels.length && r.labels[0] !== "Unlabelled" ? ` (${r.labels.join(", ")})` : "")).join(", ")}</p>
      )}
      {row.obj.comment && (
        <div className="db-comment"><b>Description in the source:</b> {row.obj.comment}
          {!hasText(a.description) && <> · used as the description unless you write one</>}</div>
      )}

      <div className="row" style={{ marginTop: 20 }}>
        <h3>Columns</h3>
        <span className="small muted">Amber edge: no description yet. Untick to leave a column out of the outputs.</span>
        <span className="spacer" />
        <label className="check small"><input type="checkbox" checked={structure} onChange={(e) => setStructure(e.target.checked)} /> Edit types and keys</label>
        <button className="btn sm" onClick={suggestNames}>Fill empty business names</button>
        {hasComments && <button className="btn sm" onClick={useComments}>Copy source descriptions</button>}
        {edits > 0 && <button className="btn sm ghost danger" onClick={clearAll}>Clear edits</button>}
      </div>
      <table className="cols">
        <thead><tr>
          <th title="Include">In</th><th>Column</th><th>Business name</th><th>Description</th><th>Classification</th><th>Tags</th>
          {structure && <><th>Type</th><th>Nullable</th>{row.kind === "table" && <th>PK</th>}</>}
        </tr></thead>
        <tbody>
          {row.obj.columns.map((c) => <ColumnRow key={c.name} row={row} col={c} pkSet={pkSet} fks={fks} structure={structure} />)}
        </tbody>
      </table>
    </div>
  );
}

function ImportResult({ result, onClose }: { result: Awaited<ReturnType<typeof api.importDescriptions>>; onClose: () => void }) {
  return (
    <Modal title="Descriptions imported" onClose={onClose} footer={<button className="btn primary" onClick={onClose}>Done</button>}>
      <div className="notice ok">{result.updated} of {result.rows} rows changed something.</div>
      {result.unmatched.length > 0 && <>
        <h3>Not found ({result.unmatched.length})</h3>
        <p className="small muted">These tables or columns aren't in the extracted sources. Check the names, or extract the table first.</p>
        <ul className="small">{result.unmatched.slice(0, 20).map((u) => <li key={u.line}>Line {u.line}: <span className="mono">{u.table}{u.column ? "." + u.column : ""}</span></li>)}</ul>
      </>}
      {result.ambiguous.length > 0 && <>
        <h3>Ambiguous ({result.ambiguous.length})</h3>
        <p className="small muted">The name exists in more than one source or schema. Fill in the source and schema columns for these rows.</p>
        <ul className="small">{result.ambiguous.slice(0, 20).map((u) => <li key={u.line}>Line {u.line}: <span className="mono">{u.table}{u.column ? "." + u.column : ""}</span> ({u.matches} matches)</li>)}</ul>
      </>}
    </Modal>
  );
}

export default function DescribeStep() {
  const { project, annotations, meta, flush, reload, toast } = useProject();
  const rows = useMemo(() => objects(project), [project]);
  const [selected, setSelected] = useState<string | null>(() => sessionStorage.getItem(`sel-${project.id}`));
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [imported, setImported] = useState<Awaited<ReturnType<typeof api.importDescriptions>> | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const editorRef = useRef<HTMLDivElement>(null);

  const current = rows.find((r) => r.key === selected) ?? rows[0] ?? null;
  useEffect(() => { if (current) sessionStorage.setItem(`sel-${project.id}`, current.key); }, [current, project.id]);

  const needsWork = (r: ObjRow) => {
    const a = annotations[r.key];
    if (a?.include === false) return false;
    const cov = columnCoverage(r, annotations);
    return !described(a, r.obj.comment) || cov.done < cov.total;
  };
  const idx = current ? rows.indexOf(current) : -1;
  const next = [...rows.slice(idx + 1), ...rows.slice(0, Math.max(idx, 0))].find(needsWork);
  const select = (k: string) => { setSelected(k); editorRef.current?.scrollTo({ top: 0 }); };

  const s = project.summary;
  if (!rows.length) return (
    <div className="page"><div className="panel"><div className="empty"><h3>Nothing extracted yet</h3>
      Choose tables and extract them, then describe them here.<div style={{ marginTop: 12 }}>
        <a className="btn primary" href={`#/p/${project.id}/tables`}>Choose tables</a></div></div></div></div>
  );
  return (
    <div className="describe">
      <datalist id="classifications">{meta.classifications.map((c) => <option key={c} value={c} />)}</datalist>
      <aside className="tree">
        <div className="tree-tools">
          <input className="input" placeholder="Find a table or column" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Find a table or column" />
          <div className="filters" role="group" aria-label="Show">
            {([["all", "All"], ["todo", "Needs description"], ["edited", "Edited"], ["excluded", "Excluded"]] as [Filter, string][]).map(([f, l]) => (
              <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>{l}</button>
            ))}
          </div>
        </div>
        <Tree rows={rows} selected={current?.key ?? null} onSelect={select} filter={filter} query={query} />
        <div className="tree-foot">
          <div style={{ marginBottom: 6 }}>{s.columns_described} of {s.columns} columns and {s.objects_described} of {s.objects} tables described</div>
          <div className="meter" style={{ marginBottom: 10 }}><i style={{ width: `${s.columns ? (100 * s.columns_described) / s.columns : 0}%` }} /></div>
          <div className="row">
            <button className="btn sm" onClick={async () => { await flush(); window.location.href = `/v1/projects/${project.id}/descriptions.csv`; }}>
              Export CSV</button>
            <button className="btn sm" onClick={() => fileRef.current?.click()}>Import CSV</button>
            <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              await flush();
              try { setImported(await api.importDescriptions(project.id, f)); await reload(); }
              catch (err) { toast(`Import failed: ${(err as Error).message}`); }
            }} />
          </div>
          {project.orphan_annotations.length > 0 && <div className="small muted" style={{ marginTop: 8 }}>
            {project.orphan_annotations.length} saved descriptions belong to tables that aren't extracted now; they come back if you extract those tables again.</div>}
        </div>
      </aside>
      <section className="editor" ref={editorRef}>
        {current ? <ObjectEditor key={current.key} row={current} hasNext={!!next} onNext={() => next && select(next.key)} />
          : <div className="placeholder-editor">Pick a table on the left.</div>}
      </section>
      {imported && <ImportResult result={imported} onClose={() => setImported(null)} />}
    </div>
  );
}
