// Project state shared by every step, with debounced autosave of annotation edits.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";
import { clean } from "./model";
import type { Annotation, Meta, Project, Summary } from "./types";

export type SaveState = { kind: "saved" | "pending" | "saving" | "error"; at?: Date; message?: string };

interface Ctx {
  project: Project;
  meta: Meta;
  annotations: Record<string, Annotation>;
  save: SaveState;
  setAnnotation: (key: string, next: Annotation) => void;
  setMany: (changes: Record<string, Annotation | null>) => void;
  replace: (p: Project) => void;
  reload: () => Promise<void>;
  flush: () => Promise<void>;
  toast: (msg: string) => void;
}

const ProjectCtx = createContext<Ctx | null>(null);
export const useProject = () => {
  const c = useContext(ProjectCtx);
  if (!c) throw new Error("useProject outside provider");
  return c;
};

export function ProjectProvider({ project: initial, meta, children, onToast }:
  { project: Project; meta: Meta; children: ReactNode; onToast: (m: string) => void }) {
  const [project, setProject] = useState(initial);
  const [annotations, setAnnotations] = useState<Record<string, Annotation>>(initial.annotations);
  const [save, setSave] = useState<SaveState>({ kind: "saved", at: new Date(initial.updated_at) });
  const pending = useRef<Record<string, Annotation | null>>({});
  const timer = useRef<number | undefined>(undefined);
  const inflight = useRef<Promise<void> | null>(null);

  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (inflight.current) await inflight.current;
    const changes = pending.current;
    if (!Object.keys(changes).length) return;
    pending.current = {};
    setSave({ kind: "saving" });
    const run = api.patchAnnotations(initial.id, changes)
      .then((res) => {
        setProject((p) => ({ ...p, version: res.version, summary: res.summary }));
        setSave(Object.keys(pending.current).length ? { kind: "pending" } : { kind: "saved", at: new Date(res.updated_at) });
      })
      .catch((e: Error) => {
        pending.current = { ...changes, ...pending.current };       // keep them and retry on next edit
        setSave({ kind: "error", message: e.message });
        timer.current = window.setTimeout(() => void flush(), 5000);
      })
      .finally(() => { inflight.current = null; });
    inflight.current = run;
    await run;
  }, [initial.id]);

  const schedule = useCallback(() => {
    setSave({ kind: "pending" });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), 700);
  }, [flush]);

  const setMany = useCallback((changes: Record<string, Annotation | null>) => {
    setAnnotations((prev) => {
      const next = { ...prev };
      for (const [k, a] of Object.entries(changes)) {
        const c = a ? clean(a) : null;
        if (c) next[k] = c; else delete next[k];
        pending.current[k] = c;
      }
      return next;
    });
    schedule();
  }, [schedule]);

  const setAnnotation = useCallback((key: string, next: Annotation) => setMany({ [key]: next }), [setMany]);

  const replace = useCallback((p: Project) => {
    setProject(p);
    // server copy + any edits not yet saved
    setAnnotations(() => {
      const merged = { ...p.annotations };
      for (const [k, a] of Object.entries(pending.current)) {
        if (a) merged[k] = a; else delete merged[k];
      }
      return merged;
    });
  }, []);

  const reload = useCallback(async () => replace(await api.project(initial.id)), [initial.id, replace]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (Object.keys(pending.current).length) { void flush(); e.preventDefault(); }
    };
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); void flush(); };
  }, [flush]);

  return (
    <ProjectCtx.Provider value={{ project, meta, annotations, save, setAnnotation, setMany, replace, reload, flush, toast: onToast }}>
      {children}
    </ProjectCtx.Provider>
  );
}

export function coveragePct(s: Summary) {
  return s.columns ? Math.round((100 * s.columns_described) / s.columns) : 0;
}
