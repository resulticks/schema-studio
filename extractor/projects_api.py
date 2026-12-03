"""REST API behind the editor UI: projects, sources, discovery, extraction, annotations, generation."""
from __future__ import annotations

import io
import re
import shutil
import zipfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .catalog import coverage
from .descriptions import export_csv, import_csv
from .extractors import DriverNotInstalledError, ExtractionError, FileAccessError
from .models import (
    FILE_EXTENSIONS, MEDIA_TYPES, Annotation, ConnectionConfig, DiscoveryResult, ExtractOptions, OutputFormat,
    SourceSpec, split_key,
)
from .projects import NeedCredentials, Project, ProjectStore, SourceState, now, redact, restore
from .service import discover, extract_source, sanitize, write_outputs
from .writers import render

MAX_UPLOAD = 20 * 1024 * 1024


class ProjectIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)


class ProjectPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    formats: list[OutputFormat] | None = None


class SourceIn(BaseModel):
    connection: ConnectionConfig
    options: ExtractOptions = Field(default_factory=ExtractOptions)
    databases: list[str] | None = None


class ResetIn(BaseModel):
    keep_annotations: bool = Field(True, description="Keep descriptions, names and labels; they reattach when the "
                                                     "same tables are extracted again")


class Credentials(BaseModel):
    password: str | None = None
    url: str | None = None
    token: str | None = None
    client_secret: str | None = None

    def given(self) -> dict[str, str]:
        return {k: v for k, v in self.model_dump().items() if v}


class DiscoverIn(BaseModel):
    connection: ConnectionConfig
    include_system_schemas: bool = False


class SourceDiscoverIn(BaseModel):
    credentials: Credentials | None = None
    include_system_schemas: bool = False


class SelectionIn(BaseModel):
    tables: list[str] | None = Field(None, description='Exact "schema.table" names; null = everything.')


class ExtractIn(BaseModel):
    sources: list[str] | None = Field(None, description="Source names to (re)extract; default all.")
    credentials: dict[str, Credentials] = Field(default_factory=dict)


class AnnotationsPatch(BaseModel):
    changes: dict[str, Annotation | None] = Field(..., description="key -> annotation (null clears it)")


class GenerateIn(BaseModel):
    formats: list[OutputFormat] = Field(..., min_length=1)
    name: str | None = None


def _status(exc: Exception) -> int:
    if isinstance(exc, DriverNotInstalledError):
        return 422
    if isinstance(exc, FileAccessError):
        return 403
    if isinstance(exc, ExtractionError):
        return 502
    return 400


def build_router(store: ProjectStore) -> APIRouter:
    r = APIRouter(prefix="/v1", tags=["projects"])

    def load(pid: str) -> Project:
        try:
            return store.get(pid)
        except KeyError:
            raise HTTPException(404, "Project not found") from None

    def view(p: Project) -> dict:
        data = p.model_dump(mode="json")
        for src, raw in zip(data["sources"], p.sources):           # show redacted URL, never secrets
            url = raw.spec.connection.url
            src["spec"]["connection"]["url"] = url.get_secret_value() if url else None
            for f in ("password", "token", "client_secret"):
                src["spec"]["connection"][f] = None
            src["credentials_in_memory"] = bool(store.vault.get(p.id, raw.spec.name))
        data["summary"] = p.summary()
        data["orphan_annotations"] = p.orphans()
        return data

    # ------------------------------------------------------------------ projects
    @r.get("/projects")
    def list_projects():
        return [p.summary() for p in store.list()]

    @r.post("/projects", status_code=201)
    def create_project(body: ProjectIn):
        return view(store.create(body.name, body.description))

    @r.get("/projects/{pid}")
    def get_project(pid: str):
        return view(load(pid))

    @r.patch("/projects/{pid}")
    def patch_project(pid: str, body: ProjectPatch):
        with store.lock(pid):
            p = load(pid)
            for field in ("name", "description", "formats"):
                if (val := getattr(body, field)) is not None:
                    setattr(p, field, val)
            return view(store.save(p))

    @r.delete("/projects/{pid}", status_code=204)
    def delete_project(pid: str):
        with store.lock(pid):
            try:
                store.delete(pid)
            except KeyError:
                raise HTTPException(404, "Project not found") from None

    # ------------------------------------------------------------------ sources
    @r.put("/projects/{pid}/sources/{name}")
    def put_source(pid: str, name: str, body: SourceIn):
        try:
            body.connection.check_secrets()
            specs = SourceSpec(name=name, connection=body.connection, options=body.options,
                               databases=body.databases).expand()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        with store.lock(pid):
            p = load(pid)
            for spec in specs:
                stored, needed, values = redact(spec.connection)
                if values:
                    store.vault.put(pid, spec.name, **values)
                spec = spec.model_copy(update={"connection": stored})
                existing = p.source(spec.name)
                if existing:
                    changed_conn = existing.spec.connection.model_dump() != stored.model_dump()
                    existing.spec = spec
                    if needed:
                        existing.secret_required, existing.secret_fields = True, needed
                    elif existing.secret_fields:
                        # edited without retyping: still need a secret only where it isn't now read from env
                        def still(f: str) -> bool:
                            if f == "url":
                                return stored.url is not None and "***" in stored.url.get_secret_value()
                            return not getattr(stored, f"{f}_env", None)
                        existing.secret_fields = [f for f in existing.secret_fields if still(f)]
                        existing.secret_required = bool(existing.secret_fields)
                    if changed_conn:
                        existing.discovery = None
                else:
                    p.sources.append(SourceState(spec=spec, secret_required=bool(needed), secret_fields=needed))
            return view(store.save(p))

    @r.delete("/projects/{pid}/sources/{name}")
    def delete_source(pid: str, name: str, drop_annotations: bool = False):
        with store.lock(pid):
            p = load(pid)
            if not p.source(name):
                raise HTTPException(404, "Source not found")
            p.sources = [s for s in p.sources if s.spec.name != name]
            shutil.rmtree(store.dir(pid) / "files" / name, ignore_errors=True)
            if drop_annotations:
                p.annotations = {k: v for k, v in p.annotations.items() if split_key(k)[0] != name}
            store.vault.drop(pid, name)
            return view(store.save(p))

    @r.post("/projects/{pid}/sources/{name}/file")
    async def upload_schema_file(pid: str, name: str, file: UploadFile = File(...), format: str = Form("auto"),
                                 dialect: str = Form("")):
        """Add or replace a source read from a schema file (SQL DDL, JSON Schema, schema JSON/YAML, DBML,
        Markdown, CSV). The file is checked before it is saved."""
        from .importers import MAX_FILE_BYTES, parse_schema_file
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$", name):
            raise HTTPException(422, "Source name: letters, digits, dot, dash and underscore; up to 63 characters")
        raw = await file.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise HTTPException(413, f"File larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        filename = Path(file.filename or "schema").name
        try:
            parsed = await run_in_threadpool(parse_schema_file, text, filename, format, dialect or None)
        except ValueError as exc:
            raise HTTPException(422, f"{filename}: {exc}") from exc
        with store.lock(pid):
            p = load(pid)
            folder = store.dir(pid) / "files" / name
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir(parents=True)
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", filename) or "schema"
            (folder / safe).write_bytes(raw)
            conn = ConnectionConfig(source_type="file", database=str((folder / safe).resolve()),
                                    options={k: v for k, v in (("format", format), ("dialect", dialect)) if v})
            existing = p.source(name)
            if existing:
                existing.spec = existing.spec.model_copy(update={"connection": conn})
                existing.discovery = None
            else:
                p.sources.append(SourceState(spec=SourceSpec(name=name, connection=conn)))
            store.save(p)
            tables = sum(len(ns.tables) + len(ns.views) for ns in parsed.namespaces)
            return {**view(p), "file": {"source": name, "filename": filename, "format": parsed.server_version,
                                        "tables": tables, "warnings": parsed.warnings}}

    @r.post("/projects/{pid}/reset")
    def reset(pid: str, body: ResetIn | None = None):
        """Start again: remove every source, its extraction and secrets, and the generated files."""
        body = body or ResetIn()
        with store.lock(pid):
            p = load(pid)
            for src in p.sources:
                store.vault.drop(pid, src.spec.name)
            p.sources, p.outputs = [], []
            shutil.rmtree(store.dir(pid) / "files", ignore_errors=True)
            if not body.keep_annotations:
                p.annotations = {}
            out_dir = store.outputs_dir(pid)
            if out_dir.exists():
                for old in out_dir.iterdir():
                    old.unlink()
            return view(store.save(p))

    @r.put("/projects/{pid}/sources/{name}/selection")
    def put_selection(pid: str, name: str, body: SelectionIn):
        with store.lock(pid):
            p = load(pid)
            src = p.source(name)
            if not src:
                raise HTTPException(404, "Source not found")
            tables = None if body.tables is None else sorted(dict.fromkeys(t.strip() for t in body.tables if t.strip()))
            src.spec.options = src.spec.options.model_copy(update={"tables": tables})
            return view(store.save(p))

    # ------------------------------------------------------------------ discovery
    @r.post("/discover", response_model=DiscoveryResult)
    async def discover_connection(body: DiscoverIn):
        """Test a connection and list its schemas, tables and views (no columns)."""
        try:
            return await run_in_threadpool(discover, body.connection, body.include_system_schemas)
        except (ExtractionError, ValueError) as exc:
            raise HTTPException(_status(exc), sanitize(str(exc), body.connection.secrets())) from exc

    @r.post("/projects/{pid}/sources/{name}/discover")
    async def discover_source(pid: str, name: str, body: SourceDiscoverIn | None = None):
        body = body or SourceDiscoverIn()
        p = load(pid)
        src = p.source(name)
        if not src:
            raise HTTPException(404, "Source not found")
        if body.credentials and body.credentials.given():
            store.vault.put(pid, name, **body.credentials.given())
        try:
            conn = restore(src, store.vault.get(pid, name))
        except NeedCredentials as exc:
            raise HTTPException(401, str(exc)) from exc
        try:
            result = await run_in_threadpool(discover, conn, body.include_system_schemas)
        except (ExtractionError, ValueError) as exc:
            raise HTTPException(_status(exc), sanitize(str(exc), conn.secrets())) from exc
        with store.lock(pid):
            p = load(pid)
            if (s := p.source(name)) is not None:
                s.discovery = result
                store.save(p)
        return result

    # ------------------------------------------------------------------ extraction
    @r.post("/projects/{pid}/extract")
    async def extract(pid: str, body: ExtractIn | None = None):
        body = body or ExtractIn()
        p = load(pid)
        names = body.sources or [s.spec.name for s in p.sources]
        unknown = [n for n in names if not p.source(n)]
        if unknown:
            raise HTTPException(404, f"Unknown source(s): {', '.join(unknown)}")
        for name, cred in body.credentials.items():
            if cred.given():
                store.vault.put(pid, name, **cred.given())

        results: dict[str, tuple] = {}
        for name in names:
            src = p.source(name)
            try:
                conn = restore(src, store.vault.get(pid, name))
            except NeedCredentials as exc:
                results[name] = (None, str(exc), True)
                continue
            spec = src.spec.model_copy(update={"connection": conn})
            schema, err = await run_in_threadpool(extract_source, spec)
            results[name] = (schema, err, False)

        with store.lock(pid):                       # re-load: annotations may have changed meanwhile
            p = load(pid)
            for name, (schema, err, need) in results.items():
                src = p.source(name)
                if src is None:
                    continue
                src.needs_credentials = need
                src.error = err
                if schema is not None:
                    src.extracted, src.status, src.extracted_at = schema, "extracted", now()
                elif src.extracted is None:
                    src.status = "failed"
            return view(store.save(p))

    # ------------------------------------------------------------------ annotations
    @r.patch("/projects/{pid}/annotations")
    def patch_annotations(pid: str, body: AnnotationsPatch):
        for key in body.changes:
            try:
                split_key(key)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        with store.lock(pid):
            p = load(pid)
            stamp = now()
            for key, ann in body.changes.items():
                if ann is None or ann.is_empty():
                    p.annotations.pop(key, None)
                else:
                    ann.updated_at = stamp
                    p.annotations[key] = ann
            store.save(p)
            return {"version": p.version, "annotations": len(p.annotations), "updated_at": p.updated_at,
                    "summary": p.summary()}

    @r.get("/projects/{pid}/descriptions.csv")
    def descriptions_csv(pid: str):
        p = load(pid)
        if not p.extracted():
            raise HTTPException(409, "Extract at least one source first")
        filename = f"{_safe(p.name)}_descriptions.csv"
        return Response(export_csv(p.extracted(), p.annotations), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @r.post("/projects/{pid}/descriptions")
    async def import_descriptions(pid: str, file: UploadFile = File(...)):
        raw = await file.read(MAX_UPLOAD + 1)
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(413, "File larger than 20 MB")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        with store.lock(pid):
            p = load(pid)
            try:
                result = import_csv(text, p.extracted(), p.annotations)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            store.save(p)
            return {**result, "version": p.version, "summary": p.summary()}

    # ------------------------------------------------------------------ outputs
    @r.get("/projects/{pid}/preview", response_class=PlainTextResponse)
    def preview(pid: str, format: OutputFormat = Query(OutputFormat.MARKDOWN)):
        try:
            return render(load(pid).merged(), format)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @r.post("/projects/{pid}/generate")
    def generate(pid: str, body: GenerateIn):
        with store.lock(pid):
            p = load(pid)
            try:
                schema = p.merged()
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            out_dir = store.outputs_dir(pid)
            if out_dir.exists():
                for old in out_dir.iterdir():
                    old.unlink()
            _, paths = write_outputs(schema, body.formats, out_dir, body.name or p.name)
            p.outputs = [{"format": fmt.value, "filename": path.name, "size_bytes": path.stat().st_size,
                          "download_url": f"/v1/projects/{pid}/files/{path.name}"}
                         for fmt, path in zip(dict.fromkeys(body.formats), paths)]
            p.formats = list(dict.fromkeys(body.formats))
            store.save(p)
            return {"files": p.outputs, "summary": schema.summary(), "coverage": coverage(schema),
                    "warnings": schema.warnings, "download_all": f"/v1/projects/{pid}/download"}

    def _file(pid: str, filename: str) -> Path:
        try:
            out_dir = store.outputs_dir(pid).resolve()
        except KeyError:
            raise HTTPException(404, "File not found") from None
        path = (out_dir / filename).resolve()
        if path.parent != out_dir or not path.is_file():
            raise HTTPException(404, "File not found")
        return path

    @r.get("/projects/{pid}/files/{filename}")
    def download(pid: str, filename: str):
        path = _file(pid, filename)
        fmt = next((f for f, ext in FILE_EXTENSIONS.items() if path.suffix == f".{ext}"), OutputFormat.JSON)
        return FileResponse(path, media_type=MEDIA_TYPES[fmt], filename=path.name)

    @r.get("/projects/{pid}/download")
    def download_all(pid: str):
        p = load(pid)
        if not p.outputs:
            raise HTTPException(409, "Generate outputs first")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in p.outputs:
                zf.write(_file(pid, f["filename"]), f["filename"])
        buf.seek(0)
        return StreamingResponse(buf, media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="{_safe(p.name)}_schema.zip"'})

    return r


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name).strip("_")[:60] or "project"
