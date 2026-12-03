import asyncio
import json

import httpx
import pytest

from docgen.config import get_settings
from docgen.enrich import document_schema
from docgen.llm import extract_json
from docgen.models import DocumentOptions, Provider
from docgen.pipeline import prepare


def fake_reply(user_text: str, fenced: bool = False) -> str:
    payload = json.loads(user_text.split("\n\nYour previous reply")[0])
    t = payload["table"]
    body = {"table": {"business_name": f"LLM {t['name']}", "description": f"Rows of {t['name']}.",
                      "domain": "Clinical"},
            "columns": [{"name": c["name"].upper(), "business_name": f"LLM {c['name']}",
                         "description": f"Meaning of {c['name']}.",
                         "pii_category": "contact" if "mob" in c["name"] else "none"} for c in t["columns"]]}
    text = json.dumps(body)
    return f"Here you go:\n```json\n{text}\n```" if fenced else text


def make_transport(provider: str, calls: list, fail_first: int = 0, always_fail: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if always_fail:
            return httpx.Response(500, text="boom")
        if len(calls) <= fail_first:
            return httpx.Response(429, headers={"retry-after": "0"}, text="slow down")
        body = json.loads(request.content)
        if provider == "anthropic":
            assert request.url.path == "/v1/messages"
            assert request.headers["x-api-key"] == "test-key"
            assert request.headers["anthropic-version"]
            user = body["messages"][0]["content"]
            return httpx.Response(200, json={"content": [{"type": "text", "text": fake_reply(user, fenced=True)}]})
        if provider in ("openai", "hosted"):
            assert request.url.path.endswith("/chat/completions")
            user = body["messages"][1]["content"]
            if provider == "openai":
                assert request.headers["authorization"] == "Bearer test-key"
                assert body["response_format"] == {"type": "json_object"}
            else:
                assert request.url.host == "llm.internal" and "response_format" not in body
            return httpx.Response(200, json={"choices": [{"message": {"content": fake_reply(user)}}]})
        if provider == "gemini":
            assert request.url.path.endswith(":generateContent")
            assert request.headers["x-goog-api-key"] == "test-key"
            user = body["contents"][0]["parts"][0]["text"]
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": fake_reply(user)}]}}]})
        raise AssertionError(provider)
    return httpx.MockTransport(handler)


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("DOCGEN_HOSTED_BASE_URL", "http://llm.internal:8000/v1")
    monkeypatch.setenv("DOCGEN_HOSTED_MODEL", "qwen2.5-32b-instruct")
    monkeypatch.setenv("DOCGEN_LLM_MAX_RETRIES", "3")
    get_settings.cache_clear()


def _run(example, provider, transport, **opts):
    schema, _, _ = prepare(example("hospital.json"), DocumentOptions())
    options = DocumentOptions(provider=provider, domain_hint="hospital", **opts)

    async def go():
        async with httpx.AsyncClient(transport=transport) as http:
            return await document_schema(schema, options, get_settings(), http=http)
    return asyncio.run(go())


@pytest.mark.parametrize("provider", ["anthropic", "openai", "gemini", "hosted"])
def test_providers_end_to_end(keys, example, provider):
    calls = []
    schema = _run(example, Provider(provider), make_transport(provider, calls))
    tables = {t.name: t for _, t in schema.all_tables()}
    assert len(calls) == len(tables)               # one call per table
    p = tables["patients"]
    assert p.business_name == "LLM patients" and p.domain == "Clinical" and p.description_source == "llm"
    mob = p.column("mob_no")
    assert mob.description == "Meaning of mob_no." and mob.pii_category == "contact"
    assert mob.description_source == "llm"          # matched case-insensitively
    assert schema.documentation["provider"] == provider and schema.documentation["model"]
    assert not schema.warnings


def test_retry_on_429_and_cache(keys, example):
    calls = []
    _run(example, Provider.OPENAI, make_transport("openai", calls, fail_first=2))
    first = len(calls)
    assert first == 15 + 2                         # two 429s retried
    calls2 = []
    _run(example, Provider.OPENAI, make_transport("openai", calls2))
    assert calls2 == []                            # served from cache


def test_failure_falls_back_to_heuristics(keys, example):
    calls = []
    schema = _run(example, Provider.ANTHROPIC, make_transport("anthropic", calls, always_fail=True))
    p = {t.name: t for _, t in schema.all_tables()}["patients"]
    assert p.description_source == "heuristic" and p.column("pat_id").description
    assert any("LLM failed" in w for w in schema.warnings)


def test_unconfigured_provider_is_reported(monkeypatch, example):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    get_settings.cache_clear()
    from docgen.llm import LLMConfigError
    with pytest.raises(LLMConfigError):
        _run(example, Provider.ANTHROPIC, make_transport("anthropic", []))


def test_existing_comments_kept_unless_overwrite(keys):
    text = '{"tables": [{"name": "t", "columns": [{"name": "c1", "type": "int", "description": "From DBA"}]}]}'
    for overwrite, expected in ((False, "From DBA"), (True, "Meaning of c1.")):
        schema, _, _ = prepare(text, DocumentOptions())
        opts = DocumentOptions(provider=Provider.GEMINI, overwrite_existing_descriptions=overwrite)

        async def go(schema=schema, opts=opts):
            async with httpx.AsyncClient(transport=make_transport("gemini", [])) as http:
                return await document_schema(schema, opts, get_settings(), http=http)
        out = asyncio.run(go())
        assert out.all_tables()[0][1].columns[0].description == expected


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('Result: {"a": 3} hope that helps') == {"a": 3}
