"""Documentation runs: an extractor project's catalog -> DocGen (LLM descriptions, Excel, PPT, ontology).

Each run lives in <data>/runs/<project id>/<run id>/ with its outputs and a run.json, so runs survive restarts
and the ontology viewer can open any of them by URL.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from docgen.config import Settings as DocgenSettings
from docgen.llm import LLMConfigError
from docgen.models import DocumentOptions, InputFormat
from docgen.pipeline import run as docgen_run

log = logging.getLogger("studio.runs")
ONTOLOGY_SUFFIXES = (".ttl", ".owl")


class RunInfo(BaseModel):
    run_id: str
    project_id: str
    project_name: str
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    options: dict = Field(default_factory=dict)
    progress: dict = Field(default_factory=dict)
    summary: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    model: str | None = None
    project_version: int | None = None
    files: list[dict] = Field(default_factory=list)
    viewer_url: str | None = None


class RunStore:
    def __init__(self, root: Path, keep: int = 20):
        self.root, self.keep = root, keep
        self.root.mkdir(parents=True, exist_ok=True)
        self._tasks: set[asyncio.Task] = set()
        self._live: dict[str, RunInfo] = {}

    # ---------------------------------------------------------------- storage
    def dir(self, pid: str, rid: str | None = None) -> Path:
        for part in (pid, rid or ""):
            if part and not part.replace("-", "").replace("_", "").isalnum():
                raise KeyError(part)
        return self.root / pid / rid if rid else self.root / pid

    def _save(self, info: RunInfo) -> None:
        d = self.dir(info.project_id, info.run_id)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "run.json.tmp"
        tmp.write_text(info.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(d / "run.json")

    def get(self, pid: str, rid: str) -> RunInfo:
        if rid in self._live:
            return self._live[rid]
        path = self.dir(pid, rid) / "run.json"
        if not path.is_file():
            raise KeyError(rid)
        info = RunInfo.model_validate_json(path.read_text(encoding="utf-8"))
        if info.status in ("queued", "running"):        # the service restarted mid-run
            info.status, info.error = "failed", "Interrupted by a restart; run it again"
        return info

    def list(self, pid: str) -> list[RunInfo]:
        d = self.dir(pid)
        if not d.is_dir():
            return []
        runs = []
        for sub in d.iterdir():
            try:
                runs.append(self.get(pid, sub.name))
            except (KeyError, ValueError):
                continue
        return sorted(runs, key=lambda r: r.created_at, reverse=True)

    def file(self, pid: str, rid: str, name: str) -> Path:
        d = self.dir(pid, rid).resolve()
        path = (d / name).resolve()
        if path.parent != d or not path.is_file() or path.name == "run.json":
            raise KeyError(name)
        return path

    def ontology(self, pid: str, rid: str) -> Path | None:
        d = self.dir(pid, rid)
        found = sorted((p for p in d.glob("*") if p.suffix in ONTOLOGY_SUFFIXES), key=lambda p: p.suffix != ".ttl")
        return found[0] if found else None

    def delete(self, pid: str, rid: str) -> None:
        if rid in self._live and self._live[rid].status in ("queued", "running"):
            raise ValueError("The run is still going")
        d = self.dir(pid, rid)
        if not d.is_dir():
            raise KeyError(rid)
        shutil.rmtree(d)

    def delete_project(self, pid: str) -> None:
        d = self.dir(pid)
        if d.is_dir():
            shutil.rmtree(d)

    def _prune(self, pid: str) -> None:
        for old in self.list(pid)[self.keep:]:
            if old.status not in ("queued", "running"):
                shutil.rmtree(self.dir(pid, old.run_id), ignore_errors=True)

    # ---------------------------------------------------------------- running
    def create(self, pid: str, name: str, version: int | None, opts: DocumentOptions) -> RunInfo:
        info = RunInfo(run_id=uuid.uuid4().hex[:12], project_id=pid, project_name=name, project_version=version,
                       options=opts.model_dump(mode="json", exclude_none=True), model=opts.model)
        self._live[info.run_id] = info
        self._save(info)
        return info

    async def execute(self, info: RunInfo, catalog_json: str, opts: DocumentOptions, settings: DocgenSettings,
                      url_prefix: str = "") -> RunInfo:
        info.status = "running"
        self._save(info)
        out = self.dir(info.project_id, info.run_id)

        def progress(done: int, total: int) -> None:
            info.progress = {"tables_done": done, "tables_total": total}

        try:
            schema, _, paths = await docgen_run(catalog_json, opts, settings, out, InputFormat.JSON,
                                                f"{info.project_name}.json", progress)
            base = f"{url_prefix}/studio/v1/projects/{info.project_id}/runs/{info.run_id}"
            info.files = [{"filename": p.name, "size_bytes": p.stat().st_size, "kind": _kind(p),
                           "download_url": f"{base}/files/{p.name}"} for p in paths]
            info.summary, info.warnings = schema.summary(), schema.warnings
            info.model = schema.documentation.get("model") or info.model
            if self.ontology(info.project_id, info.run_id):
                info.viewer_url = f"{url_prefix}/ontoview/?project={info.project_id}&run={info.run_id}"
            info.status = "completed"
        except (ValueError, LLMConfigError) as exc:
            info.status, info.error = "failed", str(exc)
        except Exception as exc:
            log.exception("Run %s failed", info.run_id)
            info.status, info.error = "failed", f"{exc.__class__.__name__}: {exc}"
        info.finished_at = datetime.now(timezone.utc)
        self._save(info)
        self._live.pop(info.run_id, None)
        self._prune(info.project_id)
        return info

    def start(self, *args, **kwargs) -> None:
        task = asyncio.create_task(self.execute(*args, **kwargs))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


def _kind(path: Path) -> str:
    return {".xlsx": "Data dictionary (Excel)", ".pptx": "ER diagram (PowerPoint)", ".ttl": "Ontology (Turtle)",
            ".owl": "Ontology (RDF/XML)", ".sql": "SQL DDL", ".dbml": "DBML", ".json": "Enriched schema (JSON)"
            }.get(path.suffix, path.suffix.lstrip(".").upper())


def dump(info: RunInfo) -> dict:
    return json.loads(info.model_dump_json())
