"""RESUL - Schema Manager (package: schema-studio): one service for the whole flow.

    /                  Schema Extractor editor and API (/v1/...): connect sources, pick tables, describe, export
    /studio/v1/...     Documentation runs: send a project's catalog to DocGen (LLM), list runs, download outputs
    /docgen/...        Schema DocGen API, for schema files from anywhere (/docgen/docs for its OpenAPI page)
    /ontoview/         OntoView graph viewer; ?project=<id>&run=<id> opens that run's ontology
"""
from __future__ import annotations

import io
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path

from .settings import configure

STUDIO = configure()          # must run before the component apps import their settings

from a2wsgi import WSGIMiddleware
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

import docgen.main as docgen_main
import extractor.main as extractor_main
from docgen.config import get_settings as docgen_settings
from docgen.llm import provider_status
from docgen.models import DocumentOptions, InputFormat, OutputKind, Provider
from docgen.pipeline import run as docgen_run
from extractor.models import OutputFormat
from extractor.writers import render
from ontoview.app import create_app as create_viewer

from . import PRODUCT, __version__
from .runs import RunStore, dump

log = logging.getLogger("studio")
projects = extractor_main.store
runs = RunStore(Path(STUDIO.data_dir).resolve() / "runs", keep=STUDIO.keep_runs)
diagrams = Path(STUDIO.data_dir).resolve() / "tmp"
diagrams.mkdir(parents=True, exist_ok=True)


class DiagramIn(BaseModel):
    max_columns_per_box: int = Field(14, ge=3, le=60, description="Columns listed in each table box")
    infer_relationships: bool = Field(True, description="Also draw suggested (inferred) relationships, dashed")
    include_views: bool = True
    title: str | None = None
    author: str | None = None


class DocumentIn(BaseModel):
    provider: Provider = Provider.HEURISTIC
    model: str | None = None
    domain_hint: str | None = Field(None, max_length=500)
    language: str = "English"
    infer_relationships: bool = True
    overwrite_existing_descriptions: bool = False
    include_views: bool = True
    outputs: list[OutputKind] = Field(default_factory=lambda: list(OutputKind))
    max_columns_per_box: int = Field(14, ge=3, le=60)
    ontology_base_iri: str | None = None
    ontology_prefix: str | None = None
    title: str | None = None
    author: str | None = None


def _project(pid: str):
    try:
        return projects.get(pid)
    except KeyError:
        raise HTTPException(404, "Project not found") from None


def build_router() -> APIRouter:
    r = APIRouter(prefix="/studio/v1", tags=["studio"])

    @r.get("/info")
    def info():
        return {"product": PRODUCT, "version": __version__, "components": {
            "extractor": extractor_main.__version__, "docgen": docgen_main.__version__,
            "ontoview": __import__("ontoview").__version__}, "providers": provider_status(docgen_settings()),
            "outputs": [k.value for k in OutputKind]}

    @r.post("/projects/{pid}/document", status_code=202)
    async def document(pid: str, body: DocumentIn, wait: bool = False):
        """Document the project's current catalog (curated descriptions included) with DocGen."""
        with projects.lock(pid):
            p = _project(pid)
            try:
                catalog = render(p.merged(), OutputFormat.JSON)
            except ValueError as exc:
                raise HTTPException(409, f"{exc}. Extract at least one source first.") from exc
        opts = DocumentOptions(**body.model_dump())
        settings = docgen_settings()
        if opts.provider != Provider.HEURISTIC:
            status = {x["provider"]: x for x in provider_status(settings)}
            if not status.get(opts.provider.value, {}).get("configured"):
                raise HTTPException(422, f"{opts.provider.value} is not configured on the server; "
                                         f"set its API key (see the README) or choose another provider")
        info = runs.create(pid, p.name, p.version, opts)
        if wait:
            return dump(await runs.execute(info, catalog, opts, settings))
        runs.start(info, catalog, opts, settings)
        return dump(info)

    @r.post("/projects/{pid}/er-diagram")
    async def er_diagram(pid: str, body: DiagramIn | None = None):
        """The project's ER diagram as an editable PowerPoint, straight away (no LLM; your descriptions are used)."""
        body = body or DiagramIn()
        with projects.lock(pid):
            p = _project(pid)
            try:
                catalog = render(p.merged(), OutputFormat.JSON)
            except ValueError as exc:
                raise HTTPException(409, f"{exc}. Extract at least one source first.") from exc
        opts = DocumentOptions(provider=Provider.HEURISTIC, outputs=[OutputKind.PPTX], **body.model_dump())
        work = Path(tempfile.mkdtemp(dir=diagrams))
        try:
            _, _, paths = await docgen_run(catalog, opts, docgen_settings(), work, InputFormat.JSON, f"{p.name}.json")
        except ValueError as exc:
            shutil.rmtree(work, ignore_errors=True)
            raise HTTPException(422, str(exc)) from exc
        pptx = next(x for x in paths if x.suffix == ".pptx")
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in p.name).strip("_")[:60] or "project"
        return FileResponse(pptx, filename=f"{safe}_ER_diagram.pptx", background=BackgroundTask(shutil.rmtree, work, True),
                            media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")

    @r.get("/projects/{pid}/runs")
    def list_runs(pid: str):
        _project(pid)
        return [dump(x) for x in runs.list(pid)]

    @r.get("/projects/{pid}/runs/{rid}")
    def get_run(pid: str, rid: str):
        try:
            return dump(runs.get(pid, rid))
        except KeyError:
            raise HTTPException(404, "Run not found") from None

    @r.delete("/projects/{pid}/runs/{rid}", status_code=204)
    def delete_run(pid: str, rid: str):
        try:
            runs.delete(pid, rid)
        except KeyError:
            raise HTTPException(404, "Run not found") from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @r.get("/projects/{pid}/runs/{rid}/files/{name}")
    def run_file(pid: str, rid: str, name: str):
        try:
            path = runs.file(pid, rid, name)
        except KeyError:
            raise HTTPException(404, "File not found") from None
        return FileResponse(path, filename=path.name)

    @r.get("/projects/{pid}/runs/{rid}/download")
    def run_zip(pid: str, rid: str):
        try:
            info = runs.get(pid, rid)
        except KeyError:
            raise HTTPException(404, "Run not found") from None
        if not info.files:
            raise HTTPException(409, "This run has no files")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in info.files:
                zf.write(runs.file(pid, rid, f["filename"]), f["filename"])
        buf.seek(0)
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in info.project_name)[:60] or "project"
        return StreamingResponse(buf, media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="{safe}_docs_{rid}.zip"'})

    return r


def _resolve(args: dict[str, str]):
    """OntoView ?project=&run= -> that run's ontology file, plus a link back to the project."""
    pid, rid = args.get("project"), args.get("run")
    if not pid or not rid:
        return None
    try:
        path = runs.ontology(pid, rid)
    except KeyError:
        return None
    return ([path], f"/#/p/{pid}/document") if path else None


def create_app() -> FastAPI:
    app = FastAPI(title=PRODUCT, version=__version__,
                  description="Extract schemas from databases and CRMs, document them with an LLM, build an OWL "
                              "ontology and explore it as a graph. Component APIs: /docs (extractor), "
                              "/docgen/docs, /ontoview/.")

    @app.get("/studio/health", tags=["studio"])
    def health():
        return {"status": "ok", "version": __version__}

    app.include_router(build_router())
    viewer = create_viewer(url_base="/ontoview/", resolver=_resolve, title=f"{PRODUCT} · Ontology viewer",
                           file_dir=Path(STUDIO.ontology_dir).resolve() if STUDIO.ontology_dir else None)
    app.mount("/docgen", docgen_main.app)
    app.mount("/ontoview", WSGIMiddleware(viewer.server))

    # deleting or resetting a project in the editor also removes its documentation runs
    @app.middleware("http")
    async def drop_runs(request, call_next):
        response = await call_next(request)
        parts = request.url.path.strip("/").split("/")
        if len(parts) >= 3 and parts[:2] == ["v1", "projects"] and response.status_code < 300 and (
                (request.method == "DELETE" and len(parts) == 3)
                or (request.method == "POST" and len(parts) == 4 and parts[3] == "reset")):
            runs.delete_project(parts[2])
        return response

    extractor_main.EXTENSIONS["studio"] = "/studio/v1/info"
    app.mount("/", extractor_main.app)        # last: the editor UI and its /v1 API
    return app


app = create_app()
