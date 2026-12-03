import { useState } from "react";
import { api } from "../api";
import { useProject } from "../store";
import Modal from "./Modal";

type Options = { max_columns_per_box: number; infer_relationships: boolean; include_views: boolean };
const DEFAULTS: Options = { max_columns_per_box: 14, infer_relationships: true, include_views: true };

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Build the project's ER diagram as an editable PowerPoint and download it. */
export function useERDiagram() {
  const { project, flush, toast } = useProject();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const download = async (opts: Options = DEFAULTS) => {
    setBusy(true); setError(null);
    try {
      await flush();
      const { blob, name } = await api.erDiagram(project.id, opts);
      save(blob, name);
      toast("ER diagram downloaded");
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  return { busy, error, download, clearError: () => setError(null) };
}

/** Top-bar button: one click, default options. */
export function ERDiagramButton() {
  const { project } = useProject();
  const { busy, error, download, clearError } = useERDiagram();
  if (!project.sources.some((s) => s.extracted)) return null;
  return <>
    <button className="btn sm on-dark" onClick={() => download()} disabled={busy}
      title="Editable PowerPoint: drag a table and its relationship lines follow">
      {busy ? "Building ER diagram…" : "ER diagram (PPT)"}</button>
    {error && <Modal title="ER diagram" onClose={clearError}
      footer={<button className="btn" onClick={clearError}>Close</button>}>
      <div className="notice error">{error}</div></Modal>}
  </>;
}

/** Generate-step panel with options. */
export function ERDiagramPanel() {
  const { busy, error, download } = useERDiagram();
  const [opts, setOpts] = useState<Options>(DEFAULTS);
  return (
    <div className="panel">
      <div className="panel-head"><h2>ER diagram</h2></div>
      <div className="panel-body">
        <p className="muted" style={{ marginTop: 0 }}>
          A PowerPoint you can edit: every table is a native shape and every relationship a connector glued to it,
          so moving a table brings its lines along. Text, colours and layout can all be changed in PowerPoint.
          Business names and your descriptions are used; it takes a few seconds and doesn't use an AI model.
        </p>
        <div className="row" style={{ gap: 18, flexWrap: "wrap" }}>
          <label className="check">Columns per table
            <select className="select" style={{ width: 80, marginLeft: 6 }} value={opts.max_columns_per_box}
              onChange={(e) => setOpts({ ...opts, max_columns_per_box: Number(e.target.value) })} aria-label="Columns per table">
              {[8, 10, 14, 20, 30, 60].map((n) => <option key={n} value={n}>{n === 60 ? "All" : n}</option>)}
            </select></label>
          <label className="check"><input type="checkbox" checked={opts.infer_relationships}
            onChange={(e) => setOpts({ ...opts, infer_relationships: e.target.checked })} /> Show suggested relationships (dashed)</label>
          <label className="check"><input type="checkbox" checked={opts.include_views}
            onChange={(e) => setOpts({ ...opts, include_views: e.target.checked })} /> Include views</label>
        </div>
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn primary" onClick={() => download(opts)} disabled={busy}>
            {busy ? "Building…" : "Download ER diagram (.pptx)"}</button>
          {error && <span className="notice error">{error}</span>}
        </div>
      </div>
    </div>
  );
}
