"""Schema Extractor microservice (FastAPI)."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response

from . import __version__
from .config import get_settings
from .extractors import (
    DriverNotInstalledError, ExtractionError, FileAccessError, driver_available, driver_package,
)
from fastapi.staticfiles import StaticFiles

from .catalog import coverage
from .importers import ACCEPT, FILE_FORMATS
from .importers.sql_ddl import DIALECTS
from .models import (
    DEFAULT_CLASSIFICATIONS, FILE_EXTENSIONS, MEDIA_TYPES, CatalogRequest, DatabaseSchema, ExtractRequest,
    ExtractResponse, FileInfo, OutputFormat, SourceType,
)
from .projects import ProjectStore
from .projects_api import build_router
from .service import extract_catalog, extract_schema, sanitize, write_outputs
from .writers import render

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("schema_extractor")

OUTPUT_DIR = Path(settings.output_dir).resolve()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9_.-]+$")

app = FastAPI(
    title="Schema Extractor Service",
    version=__version__,
    description="Extract schemas from one or many relational and document databases, add descriptions and edits, "
                "and produce schema files. The editor UI is served at / when built.",
)
store = ProjectStore(Path(settings.data_dir).resolve())
app.include_router(build_router(store))
STATIC_DIR = Path(__file__).parent / "static"
# Set by a host that mounts this app with more features (Schema Studio: {"studio": "/studio/v1/info"}),
# so the editor only asks for them when they exist.
EXTENSIONS: dict[str, str] = {}


async def _extract(req: ExtractRequest) -> DatabaseSchema:
    secrets = req.connection.secrets()
    try:
        return await run_in_threadpool(extract_schema, req)
    except DriverNotInstalledError as exc:
        raise HTTPException(422, str(exc)) from exc
    except FileAccessError as exc:
        raise HTTPException(403, sanitize(str(exc), secrets)) from exc
    except ExtractionError as exc:
        raise HTTPException(502, sanitize(str(exc), secrets)) from exc
    except ValueError as exc:
        raise HTTPException(400, sanitize(str(exc), secrets)) from exc
    except Exception as exc:  # noqa: BLE001
        log.error("Extraction failed: %s", sanitize(repr(exc), secrets))
        raise HTTPException(500, f"Extraction failed: {exc.__class__.__name__}") from exc


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}


@app.get("/v1/meta")
def meta() -> dict:
    """Everything the editor needs to build its forms."""
    return {"version": __version__, "classifications": DEFAULT_CLASSIFICATIONS,
            "formats": [f.value for f in OutputFormat],
            "sources": [{"source_type": st.value, "driver_installed": driver_available(st),
                         "install": driver_package(st)} for st in SourceType],
            "file_db_root": settings.file_db_root, "extensions": EXTENSIONS,
            "schema_files": {"formats": FILE_FORMATS, "sql_dialects": DIALECTS, "accept": ACCEPT}}


@app.post("/v1/catalog/extract")
async def extract_catalog_endpoint(req: CatalogRequest,
                                   include_schema: bool = Query(False, description="Return the merged schema too.")):
    """One-shot multi-database extraction (no project): several sources + annotations -> one set of files."""
    secrets = [x for spec in req.sources for x in spec.connection.secrets()]
    try:
        for spec in req.sources:
            spec.connection.check_secrets()
        schema, status = await run_in_threadpool(extract_catalog, req)
    except (ExtractionError, ValueError) as exc:
        raise HTTPException(502 if isinstance(exc, ExtractionError) else 400, sanitize(str(exc), secrets)) from exc
    run_id, paths = await run_in_threadpool(write_outputs, schema, req.formats, OUTPUT_DIR, req.name)
    files = [FileInfo(format=fmt, filename=p.name, size_bytes=p.stat().st_size, download_url=f"/v1/schemas/{p.name}")
             for fmt, p in zip(dict.fromkeys(req.formats), paths)]
    out = {"run_id": run_id, "sources": status, "summary": schema.summary(), "coverage": coverage(schema),
           "files": [f.model_dump() for f in files], "warnings": schema.warnings}
    if include_schema:
        out["schema_definition"] = schema.model_dump(mode="json")
    return out


@app.get("/v1/sources")
def sources() -> list[dict]:
    """Supported source types and whether their driver is installed in this deployment."""
    return [{"source_type": st.value, "driver_installed": driver_available(st),
             "install": driver_package(st)} for st in SourceType]


@app.post("/v1/extract", response_model=ExtractResponse)
async def extract(req: ExtractRequest,
                  include_schema: bool = Query(False, description="Return the full schema in the response body.")):
    """Extract a schema and write one file per requested format."""
    schema = await _extract(req)
    run_id, paths = await run_in_threadpool(write_outputs, schema, req.formats, OUTPUT_DIR, req.name)
    files = [FileInfo(format=fmt, filename=p.name, size_bytes=p.stat().st_size,
                      download_url=f"/v1/schemas/{p.name}")
             for fmt, p in zip(dict.fromkeys(req.formats), paths)]
    return ExtractResponse(
        run_id=run_id, source_type=schema.source_type, database=schema.database,
        summary=schema.summary(), files=files, warnings=schema.warnings,
        schema_definition=schema if include_schema else None,
    )


@app.post("/v1/extract/download")
async def extract_download(req: ExtractRequest, format: OutputFormat = Query(OutputFormat.JSON)):
    """Extract and stream a single schema file back without storing it."""
    schema = await _extract(req)
    content = render(schema, format)
    db = Path(schema.database).stem if schema.database else "db"
    filename = f"{schema.source_type.value}_{db}.{FILE_EXTENSIONS[format]}"
    return Response(content, media_type=MEDIA_TYPES[format],
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/v1/schemas")
def list_schemas() -> list[dict]:
    files = sorted(OUTPUT_DIR.glob("*.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"filename": p.name, "size_bytes": p.stat().st_size,
             "modified": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(),
             "download_url": f"/v1/schemas/{p.name}"} for p in files if p.is_file()]


def _resolve(filename: str) -> Path:
    path = (OUTPUT_DIR / filename).resolve()
    if not _SAFE_FILENAME.match(filename) or path.parent != OUTPUT_DIR or not path.is_file():
        raise HTTPException(404, "Schema file not found")
    return path


@app.get("/v1/schemas/{filename}")
def download_schema(filename: str):
    path = _resolve(filename)
    fmt = next((f for f, ext in FILE_EXTENSIONS.items() if path.suffix == f".{ext}"), OutputFormat.JSON)
    return FileResponse(path, media_type=MEDIA_TYPES[fmt], filename=path.name)


@app.delete("/v1/schemas/{filename}", status_code=204)
def delete_schema(filename: str):
    _resolve(filename).unlink()


if settings.serve_ui and (STATIC_DIR / "index.html").is_file():
    # registered last, so every API route above takes precedence
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="ui")
else:
    @app.get("/", include_in_schema=False)
    def root():
        from fastapi.responses import RedirectResponse
        return RedirectResponse("/docs")
