"""HTTP client shared by SaaS connectors: retries with backoff, Retry-After, and an overridable transport."""
from __future__ import annotations

import logging
import random
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from ...config import get_settings
from ..base import ExtractionError

log = logging.getLogger(__name__)

#: Tests (and offline demos) can replace the network: set to an httpx.BaseTransport.
TRANSPORT: httpx.BaseTransport | None = None
RETRYABLE = {408, 425, 429, 500, 502, 503, 504}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class AuthError(ExtractionError):
    """Credentials rejected by the API (401/403 on login)."""


def normalize_base(host: str) -> str:
    """'acme.my.salesforce.com' or 'https://acme.my.salesforce.com/' -> 'https://acme.my.salesforce.com'.

    Plain http is only accepted for local test servers."""
    host = host.strip().rstrip("/")
    if "://" not in host:
        bare = host.split("/")[0].rsplit(":", 1)[0].strip("[]")
        host = ("http://" if bare in LOCAL_HOSTS else "https://") + host
    parsed = urlparse(host)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ExtractionError(f"Not a valid host: {host}")
    if parsed.scheme == "http" and parsed.hostname not in LOCAL_HOSTS:
        raise ExtractionError("Use https for API hosts")
    return f"{parsed.scheme}://{parsed.netloc}"


class ApiClient:
    def __init__(self, base: str, headers: dict[str, str] | None = None, service: str = "API"):
        s = get_settings()
        self.base = base.rstrip("/")
        self.service = service
        self.retries = s.saas_max_retries
        self.client = httpx.Client(timeout=s.saas_timeout_s, transport=TRANSPORT, headers=headers or {},
                                   follow_redirects=False)

    def close(self) -> None:
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def set_header(self, name: str, value: str) -> None:
        self.client.headers[name] = value

    def request(self, method: str, path: str, *, ok404: bool = False, **kw) -> Any:
        url = path if path.startswith("http") else f"{self.base}{path}"
        delay = 1.0
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.client.request(method, url, **kw)
            except httpx.ConnectError as exc:
                # refused, unknown host or TLS failure: retrying won't help, say so at once
                raise ExtractionError(_connect_message(self.service, url, exc)) from exc
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt == self.retries:
                    raise ExtractionError(f"{self.service}: network error ({exc.__class__.__name__})") from exc
                time.sleep(delay + random.random() / 2)
                delay = min(delay * 2, 30)
                continue
            if resp.status_code < 300:
                return resp.json() if resp.content else None
            if resp.status_code == 404 and ok404:
                return None
            if resp.status_code in RETRYABLE and attempt < self.retries:
                ra = resp.headers.get("retry-after")
                wait = float(ra) if ra and ra.replace(".", "", 1).isdigit() else delay
                log.info("%s HTTP %s, retrying in %.1fs", self.service, resp.status_code, wait)
                time.sleep(min(wait, 30) + random.random() / 2)
                delay = min(delay * 2, 30)
                continue
            raise ApiError(self.service, resp)
        raise ExtractionError(f"{self.service}: retries exhausted")

    def get(self, path: str, **kw) -> Any:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw) -> Any:
        return self.request("POST", path, **kw)


def _connect_message(service: str, url: str, exc: Exception) -> str:
    parsed = urlparse(url)
    where = f"{parsed.scheme}://{parsed.netloc}"
    text = str(exc).lower()
    if "refused" in text or "errno 61" in text or "errno 111" in text:
        hint = "connection refused. Is the server running, and is the host and port right?"
    elif "ssl" in text or "certificate" in text or "tls" in text:
        hint = ("TLS handshake failed. For a local test server, start the host with http://"
                if parsed.hostname in LOCAL_HOSTS else "TLS handshake failed; check the host name")
    elif "name or service" in text or "nodename" in text or "getaddrinfo" in text:
        hint = "host name not found; check the spelling (for Salesforce, your My Domain)"
    else:
        hint = str(exc) or exc.__class__.__name__
    return f"{service}: couldn't connect to {where}: {hint}"


class ApiError(ExtractionError):
    def __init__(self, service: str, resp: httpx.Response):
        self.status = resp.status_code
        detail = ""
        try:
            data = resp.json()
            if isinstance(data, list) and data:
                data = data[0]
            if isinstance(data, dict):
                detail = data.get("message") or data.get("error_description") or data.get("error") or ""
                if isinstance(detail, dict):
                    detail = detail.get("message", "")
        except ValueError:
            detail = resp.text[:200]
        super().__init__(f"{service}: HTTP {resp.status_code}{': ' + str(detail)[:300] if detail else ''}")
