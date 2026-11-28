"""Provider-independent LLM adapter (OpenAI-compatible chat completions: OpenAI, Groq, Gemini).

The application never depends on this module being configured: callers catch AIUnavailable and fall back.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from django.conf import settings

DEFAULTS = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.0-flash"),
}


class AIUnavailable(Exception):
    pass


class Provider:
    name = "base"

    def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> dict:
        """Return {"content": str | None, "tool_calls": [{"id", "name", "arguments": dict}]}."""
        raise NotImplementedError


class OpenAICompatible(Provider):
    def __init__(self, name: str, base_url: str, api_key: str, model: str, timeout: int = 30):
        self.name, self.base_url, self.api_key, self.model, self.timeout = name, base_url.rstrip("/"), api_key, model, timeout

    def chat(self, messages, tools=None, json_mode=False):
        body = {"model": self.model, "messages": messages, "temperature": 0.1}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 - fixed https endpoint
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise AIUnavailable(f"The AI provider returned HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise AIUnavailable("The AI provider could not be reached.") from exc
        try:
            msg = data["choices"][0]["message"]
        except (KeyError, IndexError) as exc:
            raise AIUnavailable("The AI provider returned an unexpected response.") from exc
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append({"id": c.get("id", ""), "name": c["function"]["name"], "arguments": args})
        return {"content": msg.get("content"), "tool_calls": calls, "raw": msg}


_override: Provider | None = None


def set_provider(provider: Provider | None) -> None:
    """Used by tests to inject a deterministic provider."""
    global _override
    _override = provider


def get_provider() -> Provider:
    if _override is not None:
        return _override
    name = (settings.AI_PROVIDER or "").lower()
    if not name or not settings.AI_API_KEY:
        raise AIUnavailable("AI features are not configured for this installation.")
    base, model = DEFAULTS.get(name, ("", ""))
    base, model = settings.AI_BASE_URL or base, settings.AI_MODEL or model
    if not base or not model:
        raise AIUnavailable(f"Unknown AI provider '{name}'. Set AI_BASE_URL and AI_MODEL.")
    return OpenAICompatible(name, base, settings.AI_API_KEY, model, settings.AI_TIMEOUT)


def is_configured() -> bool:
    try:
        get_provider()
        return True
    except AIUnavailable:
        return False
