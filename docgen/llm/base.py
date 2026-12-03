"""Provider-neutral LLM client: retries, response caching and JSON extraction."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class LLMConfigError(LLMError):
    """Provider not configured (missing key / base URL)."""


RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504, 529}


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and leading/trailing prose."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise LLMError("No JSON object in model response")
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    end = text.rfind(closer)
    if end <= start:
        raise LLMError("Unterminated JSON in model response")
    return json.loads(text[start:end + 1])


class LLMClient(ABC):
    provider: str = "base"

    def __init__(self, settings: Settings, model: str | None, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.model = model or self.default_model()
        self._http = http
        self._own_http = http is None
        self.cache_dir = Path(settings.cache_dir)

    # --- to implement
    @abstractmethod
    def default_model(self) -> str | None: ...

    @abstractmethod
    def check_configured(self) -> None: ...

    @abstractmethod
    def build_request(self, system: str, user: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        """Return (url, headers, json_body)."""

    @abstractmethod
    def parse_response(self, data: dict[str, Any]) -> str:
        """Return the text content of the reply."""

    # --- shared
    async def __aenter__(self):
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self.settings.llm_timeout_s)
        return self

    async def __aexit__(self, *exc):
        if self._own_http and self._http is not None:
            await self._http.aclose()
            self._http = None

    def _cache_path(self, system: str, user: str) -> Path:
        key = hashlib.sha256(f"{self.provider}\n{self.model}\n{system}\n{user}".encode()).hexdigest()
        return self.cache_dir / self.provider / f"{key}.json"

    async def complete_json(self, system: str, user: str) -> Any:
        path = self._cache_path(system, user)
        if path.is_file():
            try:
                return json.loads(path.read_text())
            except json.JSONDecodeError:
                path.unlink(missing_ok=True)
        text = await self._call(system, user)
        try:
            result = extract_json(text)
        except (LLMError, json.JSONDecodeError):
            log.warning("%s returned non-JSON; retrying once with a stricter instruction", self.provider)
            text = await self._call(system, user + "\n\nYour previous reply was not valid JSON. "
                                    "Reply with ONLY the JSON object, no prose, no code fences.")
            result = extract_json(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result))
        return result

    async def _call(self, system: str, user: str) -> str:
        assert self._http is not None, "use 'async with client:'"
        url, headers, body = self.build_request(system, user)
        delay = 2.0
        for attempt in range(1, self.settings.llm_max_retries + 1):
            try:
                resp = await self._http.post(url, headers=headers, json=body)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt == self.settings.llm_max_retries:
                    raise LLMError(f"{self.provider}: network error: {exc}") from exc
                await asyncio.sleep(delay + random.random())
                delay *= 2
                continue
            if resp.status_code == 200:
                return self.parse_response(resp.json())
            if resp.status_code in RETRYABLE and attempt < self.settings.llm_max_retries:
                retry_after = resp.headers.get("retry-after")
                wait = float(retry_after) if retry_after and retry_after.replace(".", "").isdigit() else delay
                log.info("%s HTTP %s, retrying in %.1fs", self.provider, resp.status_code, wait)
                await asyncio.sleep(min(wait, 60) + random.random())
                delay *= 2
                continue
            raise LLMError(f"{self.provider}: HTTP {resp.status_code}: {resp.text[:300]}")
        raise LLMError(f"{self.provider}: retries exhausted")
