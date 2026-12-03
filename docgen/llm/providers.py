"""Concrete providers. All use plain HTTPS via httpx, so no vendor SDKs are required."""
from __future__ import annotations

from typing import Any

from .base import LLMClient, LLMConfigError, LLMError


class AnthropicClient(LLMClient):
    provider = "anthropic"

    def default_model(self):
        return self.settings.anthropic_model

    def check_configured(self):
        if not self.settings.anthropic_api_key:
            raise LLMConfigError("ANTHROPIC_API_KEY is not set")

    def build_request(self, system, user):
        return (
            f"{self.settings.anthropic_base_url.rstrip('/')}/v1/messages",
            {"x-api-key": self.settings.anthropic_api_key or "", "anthropic-version": "2023-06-01",
             "content-type": "application/json"},
            {"model": self.model, "max_tokens": 8000, "system": system,
             "messages": [{"role": "user", "content": user}]},
        )

    def parse_response(self, data: dict[str, Any]) -> str:
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if not text:
            raise LLMError(f"anthropic: empty response (stop_reason={data.get('stop_reason')})")
        return text


class OpenAICompatibleClient(LLMClient):
    """OpenAI Chat Completions; also used for self-hosted OpenAI-compatible servers."""
    provider = "openai"

    def default_model(self):
        return self.settings.openai_model

    def _base(self) -> str:
        return self.settings.openai_base_url

    def _key(self) -> str | None:
        return self.settings.openai_api_key

    def _json_mode(self) -> bool:
        return True

    def check_configured(self):
        if not self._key():
            raise LLMConfigError("OPENAI_API_KEY is not set")

    def build_request(self, system, user):
        body: dict[str, Any] = {"model": self.model,
                                "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": user}]}
        if self._json_mode():
            body["response_format"] = {"type": "json_object"}
        headers = {"content-type": "application/json"}
        if self._key():
            headers["authorization"] = f"Bearer {self._key()}"
        return f"{self._base().rstrip('/')}/chat/completions", headers, body

    def parse_response(self, data):
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise LLMError(f"{self.provider}: unexpected response shape") from exc
        if not text:
            raise LLMError(f"{self.provider}: empty response")
        return text


class HostedClient(OpenAICompatibleClient):
    """vLLM, Ollama (/v1), LM Studio, TGI, LiteLLM or any gateway speaking the OpenAI API."""
    provider = "hosted"

    def default_model(self):
        return self.settings.hosted_model

    def _base(self):
        return self.settings.hosted_base_url or ""

    def _key(self):
        return self.settings.hosted_api_key

    def _json_mode(self):
        return self.settings.hosted_json_mode

    def check_configured(self):
        if not self.settings.hosted_base_url:
            raise LLMConfigError("DOCGEN_HOSTED_BASE_URL is not set")
        if not self.model:
            raise LLMConfigError("Set DOCGEN_HOSTED_MODEL or pass a model")


class GeminiClient(LLMClient):
    provider = "gemini"

    def default_model(self):
        return self.settings.gemini_model

    def check_configured(self):
        if not self.settings.gemini_api_key:
            raise LLMConfigError("GEMINI_API_KEY is not set")

    def build_request(self, system, user):
        return (
            f"{self.settings.gemini_base_url.rstrip('/')}/models/{self.model}:generateContent",
            {"x-goog-api-key": self.settings.gemini_api_key or "", "content-type": "application/json"},
            {"systemInstruction": {"parts": [{"text": system}]},
             "contents": [{"role": "user", "parts": [{"text": user}]}],
             "generationConfig": {"responseMimeType": "application/json"}},
        )

    def parse_response(self, data):
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as exc:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            raise LLMError(f"gemini: no candidates{f' (blocked: {reason})' if reason else ''}") from exc
        return "".join(p.get("text", "") for p in parts)
