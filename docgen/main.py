"""Schema DocGen microservice: schema in (JSON/Markdown/DBML/CSV) -> relational schema, data dictionary, ER diagram."""
from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import ValidationError

from . import __version__
from .config import get_settings
from .jobs import JobStore
from .llm import LLMConfigError, make_client, provider_status
from .models import DocumentOptions, InputFormat, JobInfo, JobStatus, Provider
from .pipeline import prepare

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

OUTPUT_DIR = Path(settings.output_dir).resolve()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
store = JobStore(OUTPUT_DIR, settings.url_prefix)
_SAFE = re.compile(r"^[A-Za-z0-9_.-]+$")
MAX_UPLOAD = 20 * 1024 * 1024

app = FastAPI(title="Schema DocGen", version=__version__,
              description="Turn a schema (JSON, Markdown, DBML, CSV) into a documented relational schema, "
                          "an Excel data dictionary and an editable PowerPoint ER diagram.")


async def _read(file: UploadFile) -> str:
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "File larger than 20 MB")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _options(options: str | None) -> DocumentOptions:
    try:
        return DocumentOptions.model_validate(json.loads(options)) if options else DocumentOptions()
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(422, f"Invalid options JSON: {exc}") from exc


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__}


@app.get("/v1/providers")
def providers():
    """Which LLM providers have credentials configured, and their default models."""
    return provider_status(settings)


@app.post("/v1/parse")
async def parse(file: UploadFile = File(...), input_format: InputFormat | None = Form(None),
                infer_relationships: bool = Form(True), descriptions: UploadFile | None = File(None)):
    """Parse and normalize only (no LLM). Useful to check what the service understood."""
    text = await _read(file)
    extra = await _read(descriptions) if descriptions else None
    try:
        schema, fmt, stats = prepare(text, DocumentOptions(infer_relationships=infer_relationships),
                                     input_format, file.filename, extra)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(422, f"Could not parse {file.filename}: {exc}") from exc
    return {"input_format": fmt, "summary": schema.summary(), "inference": stats,
            "schema": json.loads(schema.model_dump_json())}


@app.post("/v1/jobs", response_model=JobInfo)
async def create_job(
    file: UploadFile = File(..., description="Schema file: .json, .md, .dbml or .csv"),
    options: str | None = Form(None, description='DocumentOptions as JSON, e.g. {"provider":"anthropic","domain_hint":"hospital"}'),
    input_format: InputFormat | None = Form(None),
    descriptions: UploadFile | None = File(None, description="Optional Schema Extractor descriptions CSV to apply"),
    wait: bool = Query(False, description="Run synchronously and return when finished (small schemas)."),
):
    opts = _options(options)
    if opts.provider != Provider.HEURISTIC:
        try:
            make_client(opts.provider, settings, opts.model)
        except LLMConfigError as exc:
            raise HTTPException(422, str(exc)) from exc
    text = await _read(file)
    extra = await _read(descriptions) if descriptions else None
    job = store.create(opts, file.filename)
    if wait:
        return await store.execute(job, text, opts, settings, input_format, extra)
    store.start(job, text, opts, settings, input_format, extra)
    return job


@app.get("/v1/jobs", response_model=list[JobInfo])
def list_jobs():
    return sorted(store.jobs.values(), key=lambda j: j.created_at, reverse=True)


@app.get("/v1/jobs/{job_id}", response_model=JobInfo)
def get_job(job_id: str):
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


def _job_file(job_id: str, filename: str) -> Path:
    if not _SAFE.match(job_id) or not _SAFE.match(filename):
        raise HTTPException(404, "File not found")
    path = (store.dir(job_id) / filename).resolve()
    if path.parent != store.dir(job_id).resolve() or not path.is_file():
        raise HTTPException(404, "File not found")
    return path


@app.get("/v1/jobs/{job_id}/files/{filename}")
def download(job_id: str, filename: str):
    return FileResponse(_job_file(job_id, filename), filename=filename)


@app.get("/v1/jobs/{job_id}/download")
def download_all(job_id: str):
    job = get_job(job_id)
    if job.status != JobStatus.COMPLETED:
        raise HTTPException(409, f"Job is {job.status.value}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in job.files:
            zf.write(_job_file(job_id, f["filename"]), f["filename"])
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{job_id}.zip"'})
