"""Configuration from environment variables (prefix DOCGEN_), plus provider API keys."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DOCGEN_", env_file=".env", extra="ignore",
                                      populate_by_name=True)

    output_dir: str = "./docgen_output"
    url_prefix: str = ""                        # set when mounted under a path, e.g. "/docgen" in Schema Studio
    cache_dir: str = "./.llm_cache"
    log_level: str = "INFO"

    # LLM behaviour
    llm_concurrency: int = 4
    llm_timeout_s: float = 120.0
    llm_max_retries: int = 4
    max_columns_per_call: int = 60
    max_tables_in_context: int = 150

    # Anthropic (Claude)
    anthropic_api_key: str | None = Field(None, validation_alias="ANTHROPIC_API_KEY")
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_model: str = "claude-sonnet-5-5"

    # OpenAI
    openai_api_key: str | None = Field(None, validation_alias="OPENAI_API_KEY")
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4.1-mini"

    # Google Gemini
    gemini_api_key: str | None = Field(None, validation_alias="GEMINI_API_KEY")
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = "gemini-2.5-flash"

    # Self-hosted / gateway models exposing an OpenAI-compatible API (vLLM, Ollama, LM Studio, TGI, LiteLLM...)
    hosted_base_url: str | None = None          # e.g. http://localhost:11434/v1
    hosted_api_key: str | None = None
    hosted_model: str | None = None
    hosted_json_mode: bool = False               # send response_format=json_object (only if the server supports it)


@lru_cache
def get_settings() -> Settings:
    return Settings()
