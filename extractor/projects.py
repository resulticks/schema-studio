"""Projects: a saved set of sources, table selections and annotations that the editor works on.

Stored as JSON under <data_dir>/projects/<id>/project.json (outputs in <id>/outputs/).
Passwords are never written to disk: they are held in process memory (CredentialVault) and must be
re-entered after a restart, unless the source uses `password_env`.
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr

from .catalog import iter_objects, merge
from .models import (
    SECRET_FIELDS, Annotation, ConnectionConfig, DatabaseSchema, DiscoveryResult, OutputFormat, SourceSpec,
)

_URL_PASSWORD = re.compile(r"(://[^:/@\s]+:)([^@\s]+)@")
_ID = re.compile(r"^[a-f0-9]{12}$")


def now() -> datetime:
    return datetime.now(timezone.utc)


class SourceState(BaseModel):
    spec: SourceSpec
    secret_required: bool = False
    secret_fields: list[str] = Field(default_factory=list, description="Which secrets must be re-entered after a restart")
    status: Literal["new", "extracted", "failed"] = "new"
    error: str | None = None
    needs_credentials: bool = False
    extracted_at: datetime | None = None
    extracted: DatabaseSchema | None = None
    discovery: DiscoveryResult | None = None


class Project(BaseModel):
    id: str
    name: str
    description: str | None = None
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)
    version: int = 1
    sources: list[SourceState] = Field(default_factory=list)
    annotations: dict[str, Annotation] = Field(default_factory=dict)
    formats: list[OutputFormat] = Field(default_factory=lambda: [OutputFormat.JSON, OutputFormat.MARKDOWN])
    outputs: list[dict] = Field(default_factory=list)

    def source(self, name: str) -> SourceState | None:
        return next((s for s in self.sources if s.spec.name == name), None)

    def extracted(self) -> list[tuple[str, DatabaseSchema]]:
        return [(s.spec.name, s.extracted) for s in self.sources if s.extracted is not None]

    def merged(self) -> DatabaseSchema:
        parts = [(s.spec.name, s.extracted, s.error) for s in self.sources if s.extracted is not None]
        if not parts:
            raise ValueError("Nothing extracted yet: add a source and run Extract first")
        schema = merge(self.name, parts, self.annotations)
        for s in self.sources:
            if s.extracted is None and s.error:
                schema.warnings.append(f"[{s.spec.name}] not included: {s.error}")
        return schema

    def object_keys(self) -> set[str]:
        return {ref.key for name, schema in self.extracted() for ref in iter_objects(schema, name)}

    def orphans(self) -> list[str]:
        keys = self.object_keys()
        return sorted(k for k in self.annotations if k not in keys)

    def summary(self) -> dict:
        objs = cols = obj_desc = col_desc = 0
        excluded_parent = None
        for name, schema in self.extracted():
            for ref in iter_objects(schema, name):
                ann = self.annotations.get(ref.key)
                if ref.kind != "column":
                    excluded_parent = ref.key if ann is not None and not ann.include else None
                if (ann is not None and not ann.include) or (ref.kind == "column" and excluded_parent
                                                              and ref.key.startswith(excluded_parent + "\x1f")):
                    continue                     # excluded objects don't count towards coverage
                described = bool((ann and ann.description) or getattr(ref.obj, "comment", None))
                if ref.kind == "column":
                    cols += 1
                    col_desc += described
                else:
                    objs += 1
                    obj_desc += described
        return {"id": self.id, "name": self.name, "description": self.description,
                "updated_at": self.updated_at, "sources": len(self.sources),
                "extracted_sources": sum(1 for s in self.sources if s.extracted is not None),
                "objects": objs, "objects_described": obj_desc, "columns": cols, "columns_described": col_desc,
                "annotations": len(self.annotations)}


class NeedCredentials(Exception):
    pass


class CredentialVault:
    """In-memory only. Keyed by (project id, source name)."""

    def __init__(self):
        self._items: dict[tuple[str, str], dict[str, str]] = {}
        self._lock = threading.Lock()

    def put(self, project: str, source: str, password: str | None = None, url: str | None = None,
            **others: str | None) -> None:
        with self._lock:
            entry = self._items.setdefault((project, source), {})
            for k, v in {"password": password, "url": url, **others}.items():
                if v:
                    entry[k] = v

    def get(self, project: str, source: str) -> dict[str, str]:
        with self._lock:
            return dict(self._items.get((project, source), {}))

    def drop(self, project: str, source: str | None = None) -> None:
        with self._lock:
            for key in [k for k in self._items if k[0] == project and (source is None or k[1] == source)]:
                del self._items[key]


def redact(conn: ConnectionConfig) -> tuple[ConnectionConfig, list[str], dict[str, str]]:
    """Strip secrets for storage. Returns (stored copy, names of secrets needed later, secret values)."""
    secrets = conn.inline_secrets()
    url = conn.url.get_secret_value() if conn.url else None
    stored_url = _URL_PASSWORD.sub(r"\1***@", url) if url else None
    if url is not None and stored_url != url:
        secrets["url"] = url
    update = {f: None for f in SECRET_FIELDS}
    update["url"] = SecretStr(stored_url) if stored_url is not None else None
    return conn.model_copy(update=update), sorted(secrets), secrets


def restore(state: SourceState, vault_entry: dict[str, str]) -> ConnectionConfig:
    conn = state.spec.connection
    if not state.secret_required:
        return conn
    needed = state.secret_fields or ["password"]
    missing = [f for f in needed if f not in vault_entry and not (f == "url" and "password" in vault_entry)]
    if missing:
        names = ", ".join({"password": "password", "token": "token", "client_secret": "client secret",
                           "url": "password"}.get(m, m) for m in missing)
        raise NeedCredentials(f"Credentials required: secrets are not saved, so enter the {names} again "
                              "(or switch the source to an environment variable).")
    update = {f: SecretStr(vault_entry[f]) for f in SECRET_FIELDS if f in vault_entry}
    if "url" in vault_entry:
        update["url"] = SecretStr(vault_entry["url"])
    elif conn.url is not None and "***" in conn.url.get_secret_value() and "password" in vault_entry:
        update["url"] = SecretStr(conn.url.get_secret_value().replace("***", vault_entry["password"], 1))
    return conn.model_copy(update=update)


class ProjectStore:
    def __init__(self, root: Path):
        self.root = root / "projects"
        self.root.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()
        self.vault = CredentialVault()

    def lock(self, pid: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(pid, threading.RLock())

    def dir(self, pid: str) -> Path:
        if not _ID.match(pid):
            raise KeyError(pid)
        return self.root / pid

    def outputs_dir(self, pid: str) -> Path:
        return self.dir(pid) / "outputs"

    def list(self) -> list[Project]:
        out = []
        for p in sorted(self.root.glob("*/project.json")):
            try:
                out.append(Project.model_validate_json(p.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001 - a corrupt file must not break the listing
                continue
        return sorted(out, key=lambda p: p.updated_at, reverse=True)

    def get(self, pid: str) -> Project:
        path = self.dir(pid) / "project.json"
        if not path.is_file():
            raise KeyError(pid)
        return Project.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, project: Project, bump: bool = True) -> Project:
        if bump:
            project.version += 1
            project.updated_at = now()
        d = self.dir(project.id)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "project.json.tmp"
        data = project.model_dump(mode="json")
        # SecretStr serialises as '**********'; store the redacted URL itself
        for src, raw in zip(data["sources"], project.sources):
            url = raw.spec.connection.url
            src["spec"]["connection"]["url"] = url.get_secret_value() if url else None
            for f in SECRET_FIELDS:
                src["spec"]["connection"][f] = None
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(d / "project.json")
        return project

    def create(self, name: str, description: str | None = None) -> Project:
        project = Project(id=uuid.uuid4().hex[:12], name=name.strip() or "Untitled", description=description)
        return self.save(project, bump=False)

    def delete(self, pid: str) -> None:
        d = self.dir(pid)
        if not d.is_dir():
            raise KeyError(pid)
        shutil.rmtree(d)
        self.vault.drop(pid)
