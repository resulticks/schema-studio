"""Studio settings (env prefix STUDIO_). One data folder holds every component's state:

    <data_dir>/projects   extractor projects (no secrets: those live in memory only)
    <data_dir>/extracts   extractor output files
    <data_dir>/runs       documentation runs (DocGen outputs + run.json)
    <data_dir>/docgen     files from the standalone DocGen API (/docgen/v1/jobs)
    <data_dir>/llm_cache  cached LLM answers, so re-runs cost nothing
"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class StudioSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STUDIO_", env_file=".env", extra="ignore")

    data_dir: str = "./studio_data"
    keep_runs: int = 20                      # documentation runs kept per project
    ontology_dir: str | None = None          # optional folder listed in the viewer's "open from folder"
    host: str = "127.0.0.1"
    port: int = 8080


def load_env_file(path: Path = Path(".env")) -> None:
    """Put KEY=value lines from .env into the process environment (real environment variables win), so database
    passwords referenced by name in a source ("Environment variable on the server") can live in .env too."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key and value:
            os.environ.setdefault(key, value)


def configure() -> StudioSettings:
    """Point the components at the shared data folder unless their own variables are already set."""
    load_env_file()
    s = StudioSettings()
    root = Path(s.data_dir).resolve()
    for key, sub in (("SCHEMA_EXTRACTOR_DATA_DIR", "projects"), ("SCHEMA_EXTRACTOR_OUTPUT_DIR", "extracts"),
                     ("DOCGEN_OUTPUT_DIR", "docgen"), ("DOCGEN_CACHE_DIR", "llm_cache")):
        os.environ.setdefault(key, str(root / sub))
    os.environ.setdefault("DOCGEN_URL_PREFIX", "/docgen")
    root.mkdir(parents=True, exist_ok=True)
    return s
