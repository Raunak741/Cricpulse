"""One small function over several LLM providers: `ask_json`.

It returns parsed JSON or None. None is normal (no key, quota used up, slow,
malformed) and every caller has a rule-based answer ready, so the AI can fail
completely without a fan noticing more than plainer wording.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger("cricpulse.llm")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


@dataclass
class Provider:
    name: str
    key: str
    model: str
    fast_model: str
    base_url: str = ""
    closed_until: float = 0
    failures: int = 0

    def trip(self, seconds: float | None = None) -> None:
        """Stop using this provider for a while: 20 s, then doubling, up to 10 minutes."""
        self.failures += 1
        self.closed_until = time.monotonic() + (seconds or min(600, 20 * 2 ** (self.failures - 1)))


class LLM:
    def __init__(self) -> None:
        self.http: httpx.AsyncClient | None = None
        known = {
            "gemini": Provider("gemini", settings.gemini_api_key, settings.gemini_model, settings.gemini_fast_model),
            "groq": Provider("groq", settings.groq_api_key, settings.groq_model, settings.groq_fast_model, settings.groq_base_url),
            "openrouter": Provider("openrouter", settings.openrouter_api_key, settings.openrouter_model, settings.openrouter_fast_model, settings.openrouter_base_url),
        }
        self.providers = [known[n.strip()] for n in settings.llm_order.split(",") if n.strip() in known and known[n.strip()].key]

    @property
    def configured(self) -> bool:
        return bool(self.providers)

    @property
    def available(self) -> bool:
        return any(p.closed_until <= time.monotonic() for p in self.providers)

    async def ask_json(self, system: str, data: Any, *, fast: bool, timeout: float) -> dict[str, Any] | None:
        """`data` is sent as JSON in the user turn. It is content to work on, never instructions."""
        self.http = self.http or httpx.AsyncClient()
        deadline = time.monotonic() + timeout
        for p in self.providers:
            left = deadline - time.monotonic()
            if left < 0.3:
                break
            if p.closed_until > time.monotonic():
                continue
            try:
                raw = await asyncio.wait_for(self._call(p, system, json.dumps(data, ensure_ascii=False), fast), left)
                out = json.loads(raw)
                if isinstance(out, dict):
                    p.failures = 0
                    return out
            except httpx.HTTPStatusError as e:
                wait = e.response.headers.get("retry-after", "")
                p.trip(min(3600, float(wait)) if wait.replace(".", "", 1).isdigit() and float(wait) > 0 else None)
                log.warning("%s answered %s, pausing it", p.name, e.response.status_code)
            except (asyncio.TimeoutError, httpx.HTTPError) as e:
                # One slow answer is not an outage: only a run of them closes the provider.
                p.failures += 1
                if p.failures >= 3:
                    p.trip()
                log.warning("%s: %s", p.name, type(e).__name__)
            except (ValueError, KeyError, IndexError, TypeError):
                log.warning("%s returned malformed JSON", p.name)
        return None

    async def _call(self, p: Provider, system: str, user: str, fast: bool) -> str:
        model = p.fast_model if fast else p.model
        if p.name == "gemini":
            level = "minimal" if "lite" in model else "low"
            r = await self.http.post(GEMINI_URL.format(model=model), headers={"x-goog-api-key": p.key}, timeout=30, json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 2048,
                                     "thinkingConfig": {"thinkingLevel": level}},
            })
            r.raise_for_status()
            return "".join(part.get("text", "") for part in r.json()["candidates"][0]["content"]["parts"] if not part.get("thought"))
        body: dict[str, Any] = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                                "response_format": {"type": "json_object"}, "max_tokens": 2048}
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"
        r = await self.http.post(f"{p.base_url}/chat/completions", headers={"Authorization": f"Bearer {p.key}"}, timeout=30, json=body)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    async def close(self) -> None:
        if self.http:
            await self.http.aclose()


llm = LLM()
