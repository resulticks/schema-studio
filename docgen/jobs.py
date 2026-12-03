"""In-process job runner. For multiple replicas, swap for a queue (Celery/RQ/Arq) + shared storage."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings
from .llm import LLMConfigError
from .models import DocumentOptions, InputFormat, JobInfo, JobStatus
from .pipeline import run

log = logging.getLogger(__name__)


class JobStore:
    def __init__(self, root: Path, url_prefix: str = ""):
        self.root = root
        self.url_prefix = url_prefix.rstrip("/")
        self.jobs: dict[str, JobInfo] = {}
        self._tasks: set[asyncio.Task] = set()

    def dir(self, job_id: str) -> Path:
        return self.root / job_id

    def create(self, opts: DocumentOptions, filename: str | None) -> JobInfo:
        job = JobInfo(job_id=uuid.uuid4().hex[:12], status=JobStatus.QUEUED, input_filename=filename,
                      provider=opts.provider, model=opts.model)
        self.jobs[job.job_id] = job
        return job

    async def execute(self, job: JobInfo, text: str, opts: DocumentOptions, settings: Settings,
                      fmt: InputFormat | None, descriptions: str | None = None) -> JobInfo:
        job.status = JobStatus.RUNNING

        def progress(done: int, total: int):
            job.progress = {"tables_done": done, "tables_total": total}

        try:
            schema, used_fmt, paths = await run(text, opts, settings, self.dir(job.job_id), fmt,
                                                job.input_filename, progress, descriptions=descriptions)
            job.input_format = used_fmt
            job.model = schema.documentation.get("model")
            job.summary = schema.summary()
            job.warnings = schema.warnings
            job.files = [{"filename": p.name, "size_bytes": p.stat().st_size,
                          "download_url": f"{self.url_prefix}/v1/jobs/{job.job_id}/files/{p.name}"} for p in paths]
            job.status = JobStatus.COMPLETED
        except (ValueError, LLMConfigError) as exc:
            job.status, job.error = JobStatus.FAILED, str(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("Job %s failed", job.job_id)
            job.status, job.error = JobStatus.FAILED, f"{exc.__class__.__name__}: {exc}"
        job.finished_at = datetime.now(timezone.utc)
        return job

    def start(self, job: JobInfo, *args) -> None:
        task = asyncio.create_task(self.execute(job, *args))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
