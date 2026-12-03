import { useEffect, useState } from "react";
import { api } from "../api";
import { ProjectProvider, coveragePct, useProject } from "../store";
import type { Meta, Project, StudioInfo } from "../types";
import DocumentStep from "./DocumentStep";
import { ERDiagramButton } from "./ERDiagram";
import DescribeStep from "./DescribeStep";
import GenerateStep from "./GenerateStep";
import SourcesStep from "./SourcesStep";
import TablesStep from "./TablesStep";

const STEPS = [
  { id: "sources", label: "Sources" },
  { id: "tables", label: "Tables" },
  { id: "describe", label: "Describe" },
  { id: "generate", label: "Generate" },
];
const STUDIO_STEPS = [...STEPS, { id: "document", label: "Document" }];

export default function Workspace({ id, step, meta, studio, toast }:
  { id: string; step: string; meta: Meta; studio: StudioInfo | null; toast: (m: string) => void }) {
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.project(id).then(setProject).catch((e) => setError(e.message)); }, [id]);
  if (error) return <div className="projects"><div className="notice error">{error}</div><p style={{ marginTop: 12 }}><a href="#/">Back to projects</a></p></div>;
  if (!project) return null;
  return (
    <ProjectProvider project={project} meta={meta} onToast={toast}>
      <Shell step={step} studio={studio} />
    </ProjectProvider>
  );
}

function SaveIndicator() {
  const { save } = useProject();
  const text = save.kind === "saved" ? `Saved${save.at ? " " + save.at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}`
    : save.kind === "error" ? `Not saved: ${save.message ?? "retrying"}` : "Saving…";
  return <span className={`save-state ${save.kind === "saved" ? "" : save.kind === "error" ? "error" : "pending"}`} title={save.message}>
    <span className="dot" />{text}
  </span>;
}

function Shell({ step, studio }: { step: string; studio: StudioInfo | null }) {
  const { project } = useProject();
  const s = project.summary;
  const extracted = project.sources.some((x) => x.extracted);
  const sub: Record<string, string> = {
    sources: project.sources.length ? `${project.sources.length} source${project.sources.length === 1 ? "" : "s"}` : "Add a source",
    tables: extracted ? `${s.objects} tables and views` : "Pick and extract",
    describe: s.columns ? `${coveragePct(s)}% of columns described` : "After extraction",
    generate: project.outputs.length ? `${project.outputs.length} files` : "Schema files",
    document: "AI docs and ontology",
  };
  const done: Record<string, boolean> = { sources: project.sources.length > 0, tables: extracted,
    describe: s.columns > 0 && s.columns_described === s.columns, generate: project.outputs.length > 0,
    document: false };
  const steps = studio ? STUDIO_STEPS : STEPS;
  return (
    <div className="shell">
      <header className="topbar">
        <a className="brand" href="#/">{studio ? studio.product : "Schema Extractor"}</a>
        <span className="crumb">/</span>
        <span className="project-name">{project.name}</span>
        <span className="spacer" />
        {studio && <ERDiagramButton />}
        <SaveIndicator />
      </header>
      <div className="workspace">
        <nav className="steps" aria-label="Steps">
          {steps.map((x, i) => (
            <a key={x.id} href={`#/p/${project.id}/${x.id}`} aria-current={step === x.id ? "page" : undefined}
              className={`step ${step === x.id ? "active" : ""} ${done[x.id] && step !== x.id ? "complete" : ""}`}>
              <span className="num">{done[x.id] && step !== x.id ? "✓" : i + 1}</span>
              <span><div className="label">{x.label}</div><div className="sub">{sub[x.id]}</div></span>
            </a>
          ))}
          <div className="foot small muted">
            Passwords, tokens and secrets are kept in memory only and are never written to disk.
          </div>
        </nav>
        <main className="main" style={step === "describe" ? { overflow: "hidden" } : undefined}>
          {step === "sources" && <SourcesStep />}
          {step === "tables" && <TablesStep />}
          {step === "describe" && <DescribeStep />}
          {step === "generate" && <GenerateStep studio={!!studio} />}
          {step === "document" && studio && <DocumentStep studio={studio} />}
        </main>
      </div>
    </div>
  );
}
