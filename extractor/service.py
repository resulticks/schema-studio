"""Shared orchestration used by both the API and the CLI."""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from concurrent.futures import ThreadPoolExecutor

from .catalog import merge
from .extractors import ExtractionError, get_extractor
from .models import (
    FILE_EXTENSIONS, CatalogRequest, ConnectionConfig, DatabaseSchema, DiscoveryResult, ExtractOptions,
    ExtractRequest, OutputFormat, SourceSpec,
)
from .writers import render

log = logging.getLogger(__name__)

_URL_CREDENTIALS = re.compile(r"(://[^:/@\s]+:)[^@\s]+@")


def sanitize(message: str, secrets: list[str]) -> str:
    """Strip passwords / URLs from error text before it leaves the service."""
    for secret in sorted(secrets, key=len, reverse=True):
        if secret and len(secret) >= 4:           # scrubbing 1-3 char values would mangle the whole message
            message = message.replace(secret, "***")
    return _URL_CREDENTIALS.sub(r"\1***@", message)


def extract_schema(request: ExtractRequest) -> DatabaseSchema:
    extractor = get_extractor(request.connection, request.options)
    schema = extractor.extract()
    secrets = request.connection.secrets()
    schema.warnings = [sanitize(w, secrets) for w in schema.warnings]
    log.info("Extracted %s: %s", request.connection.source_type.value, schema.summary())
    return schema


def discover(connection: ConnectionConfig, include_system: bool = False) -> DiscoveryResult:
    extractor = get_extractor(connection, ExtractOptions(include_system_schemas=include_system))
    result = extractor.discover()
    result.warnings = [sanitize(w, connection.secrets()) for w in result.warnings]
    return result


def extract_source(spec: SourceSpec) -> tuple[DatabaseSchema | None, str | None]:
    """Extract one source; returns (schema, None) or (None, sanitized error)."""
    try:
        return extract_schema(ExtractRequest(connection=spec.connection, options=spec.options)), None
    except (ExtractionError, ValueError) as exc:
        return None, sanitize(str(exc), spec.connection.secrets())
    except Exception as exc:  # noqa: BLE001
        log.exception("Source %s failed", spec.name)
        return None, f"{exc.__class__.__name__}: {sanitize(str(exc), spec.connection.secrets())[:300]}"


def extract_catalog(request: CatalogRequest, max_workers: int = 4) -> tuple[DatabaseSchema, dict]:
    """Extract every source (in parallel), apply annotations, merge. Returns (schema, per-source status)."""
    specs = [s for spec in request.sources for s in spec.expand()]
    with ThreadPoolExecutor(max_workers=min(max_workers, len(specs))) as pool:
        results = list(pool.map(extract_source, specs))
    status = {spec.name: {"ok": err is None, "error": err,
                          "summary": schema.summary() if schema else None}
              for spec, (schema, err) in zip(specs, results)}
    failed = [n for n, st in status.items() if not st["ok"]]
    if failed and (not request.continue_on_error or len(failed) == len(specs)):
        raise ExtractionError("; ".join(f"{n}: {status[n]['error']}" for n in failed))
    merged = merge(request.name, [(spec.name, schema, err) for spec, (schema, err) in zip(specs, results)],
                   request.annotations)
    return merged, status


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:60] or "schema"


def write_outputs(schema: DatabaseSchema, formats: list[OutputFormat], out_dir: Path,
                  name: str | None = None) -> tuple[str, list[Path]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex[:8]
    db = Path(schema.database).stem if schema.database else "db"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stem = f"{_slug(name or f'{schema.source_type.value}_{db}')}_{stamp}_{run_id}"
    paths = []
    for fmt in dict.fromkeys(formats):  # de-duplicate, keep order
        path = out_dir / f"{stem}.{FILE_EXTENSIONS[fmt]}"
        path.write_text(render(schema, fmt), encoding="utf-8")
        paths.append(path)
    return run_id, paths
