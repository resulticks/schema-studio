"""Service configuration, read from environment variables (prefix SCHEMA_EXTRACTOR_)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCHEMA_EXTRACTOR_", env_file=".env", extra="ignore")

    output_dir: str = "./schema_output"
    data_dir: str = "./schema_data"            # editor projects (no passwords are stored)
    serve_ui: bool = True                       # serve the React editor at / when it has been built
    # If set, sqlite/duckdb file paths must live under this directory (blocks arbitrary file reads).
    file_db_root: str | None = None
    # MongoDB schema inference
    mongo_sample_size: int = 500
    mongo_timeout_ms: int = 10_000
    mongo_max_depth: int = 8
    mongo_array_sample: int = 50
    # SaaS connectors
    salesforce_api_version: str = "v62.0"
    hubspot_base_url: str = "https://api.hubapi.com"
    saas_concurrency: int = 4
    saas_timeout_s: float = 60.0
    saas_max_retries: int = 5
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
