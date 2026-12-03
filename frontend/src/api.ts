import type {
  Annotation, Connection, Credentials, Discovery, DocumentRequest, ExtractOptions, Meta, OutputFile, Project, Run, StudioInfo,
  Summary,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: {} };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["content-type"] = "application/json";
  }
  const res = await fetch(path, init);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") msg = data.detail;
      else if (Array.isArray(data.detail))
        msg = data.detail.map((d: { loc?: string[]; msg: string }) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, msg);
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") || "";
  return (type.includes("json") ? res.json() : res.text()) as Promise<T>;
}

const enc = encodeURIComponent;

export const api = {
  meta: () => call<Meta>("GET", "/v1/meta"),
  projects: () => call<Summary[]>("GET", "/v1/projects"),
  createProject: (name: string, description?: string) => call<Project>("POST", "/v1/projects", { name, description }),
  project: (id: string) => call<Project>("GET", `/v1/projects/${id}`),
  patchProject: (id: string, body: Partial<{ name: string; description: string; formats: string[] }>) =>
    call<Project>("PATCH", `/v1/projects/${id}`, body),
  deleteProject: (id: string) => call<void>("DELETE", `/v1/projects/${id}`),
  putSource: (id: string, name: string, connection: Connection, options: ExtractOptions, databases?: string[]) =>
    call<Project>("PUT", `/v1/projects/${id}/sources/${enc(name)}`, { connection, options, databases }),
  deleteSource: (id: string, name: string, dropAnnotations = false) =>
    call<Project>("DELETE", `/v1/projects/${id}/sources/${enc(name)}?drop_annotations=${dropAnnotations}`),
  testConnection: (connection: Connection) => call<Discovery>("POST", "/v1/discover", { connection }),
  discover: (id: string, name: string, credentials?: Credentials) =>
    call<Discovery>("POST", `/v1/projects/${id}/sources/${enc(name)}/discover`, credentials ? { credentials } : {}),
  setSelection: (id: string, name: string, tables: string[] | null) =>
    call<Project>("PUT", `/v1/projects/${id}/sources/${enc(name)}/selection`, { tables }),
  extract: (id: string, sources?: string[], credentials?: Record<string, Credentials>) =>
    call<Project>("POST", `/v1/projects/${id}/extract`, { sources, credentials: credentials || {} }),
  patchAnnotations: (id: string, changes: Record<string, Annotation | null>) =>
    call<{ version: number; annotations: number; updated_at: string; summary: Summary }>(
      "PATCH", `/v1/projects/${id}/annotations`, { changes }),
  importDescriptions: (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return call<{ rows: number; updated: number; unmatched: { line: number; table: string; column: string }[];
      ambiguous: { line: number; table: string; column: string; matches: number }[] }>(
      "POST", `/v1/projects/${id}/descriptions`, fd);
  },
  preview: (id: string, format: string) => call<string>("GET", `/v1/projects/${id}/preview?format=${format}`),
  generate: (id: string, formats: string[], name?: string) =>
    call<{ files: OutputFile[]; download_all: string; warnings: string[];
      coverage: { objects: number; objects_described: number; columns: number; columns_described: number } }>(
      "POST", `/v1/projects/${id}/generate`, { formats, name }),
  uploadSchemaFile: (id: string, name: string, file: File, format: string, dialect: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("format", format);
    fd.append("dialect", dialect);
    return call<Project & { file: { filename: string; format: string; tables: number; warnings: string[] } }>(
      "POST", `/v1/projects/${id}/sources/${enc(name)}/file`, fd);
  },
  resetProject: (id: string, keepAnnotations: boolean) =>
    call<Project>("POST", `/v1/projects/${id}/reset`, { keep_annotations: keepAnnotations }),
  // Schema Studio only (absent when the extractor runs on its own): AI documentation runs
  studioInfo: () => call<StudioInfo>("GET", "/studio/v1/info"),
  document: (id: string, body: DocumentRequest) => call<Run>("POST", `/studio/v1/projects/${id}/document`, body),
  runs: (id: string) => call<Run[]>("GET", `/studio/v1/projects/${id}/runs`),
  run: (id: string, rid: string) => call<Run>("GET", `/studio/v1/projects/${id}/runs/${rid}`),
  erDiagram: async (id: string, body: { max_columns_per_box: number; infer_relationships: boolean; include_views: boolean }) => {
    const res = await fetch(`/studio/v1/projects/${id}/er-diagram`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try { const d = await res.json(); if (typeof d.detail === "string") msg = d.detail; } catch { /* not JSON */ }
      throw new ApiError(res.status, msg);
    }
    const name = /filename="?([^";]+)"?/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? "ER_diagram.pptx";
    return { blob: await res.blob(), name };
  },
  deleteRun: (id: string, rid: string) => call<void>("DELETE", `/studio/v1/projects/${id}/runs/${rid}`),
};
