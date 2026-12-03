import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import Projects from "./components/Projects";
import Workspace from "./components/Workspace";
import type { Meta, StudioInfo } from "./types";

function useHash() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

export default function App() {
  const hash = useHash();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [studio, setStudio] = useState<StudioInfo | null | undefined>(undefined);   // null: extractor on its own
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    api.meta().then((m) => {
      setMeta(m);
      if (m.extensions?.studio) api.studioInfo().then(setStudio).catch(() => setStudio(null));
      else setStudio(null);
    }).catch((e) => setError(`Can't reach the service: ${e.message}`));
  }, []);
  useEffect(() => { document.title = studio ? studio.product : "Schema Extractor"; }, [studio]);
  const showToast = useCallback((m: string) => {
    setToast(m);
    window.setTimeout(() => setToast((t) => (t === m ? null : t)), 3200);
  }, []);

  const m = hash.match(/^#\/p\/([a-f0-9]{12})(?:\/(\w+))?/);
  if (error) return <div className="projects"><div className="notice error">{error}</div></div>;
  if (!meta || studio === undefined) return null;
  return (
    <>
      {m ? <Workspace key={m[1]} id={m[1]} step={m[2] || "sources"} meta={meta} studio={studio} toast={showToast} />
        : <Projects meta={meta} studio={studio} />}
      {toast && <div className="toast" role="status">{toast}</div>}
    </>
  );
}
