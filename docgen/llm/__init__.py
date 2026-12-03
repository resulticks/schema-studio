from ..config import Settings
from ..models import Provider
from .base import LLMClient, LLMConfigError, LLMError, extract_json
from .providers import AnthropicClient, GeminiClient, HostedClient, OpenAICompatibleClient

CLIENTS: dict[Provider, type[LLMClient]] = {
    Provider.ANTHROPIC: AnthropicClient,
    Provider.OPENAI: OpenAICompatibleClient,
    Provider.GEMINI: GeminiClient,
    Provider.HOSTED: HostedClient,
}


def make_client(provider: Provider, settings: Settings, model: str | None = None, http=None) -> LLMClient:
    client = CLIENTS[provider](settings, model, http)
    client.check_configured()
    return client


def provider_status(settings: Settings) -> list[dict]:
    out = [{"provider": Provider.HEURISTIC.value, "configured": True, "default_model": None}]
    for p, cls in CLIENTS.items():
        c = cls(settings, None)
        try:
            c.check_configured()
            ok = True
        except LLMConfigError:
            ok = False
        out.append({"provider": p.value, "configured": ok, "default_model": c.model})
    return out


__all__ = ["LLMClient", "LLMConfigError", "LLMError", "extract_json", "make_client", "provider_status"]
