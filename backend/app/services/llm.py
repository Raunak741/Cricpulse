"""One small function over several LLM providers: `ask_json`.

It returns parsed JSON or None. None is normal (no key, quota used up, slow,
malformed) and every caller has a rule-based answer ready, so the AI can fail
completely without a fan noticing more than plainer wording.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger("cricpulse.llm")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


@dataclass
class Endpoint:
    """One model at one provider. Each has its own breaker: a busy big model must not silence the small one."""
    provider: str
    key: str
    model: str
    base_url: str = ""
    closed_until: float = 0
    failures: int = 0

    @property
    def open(self) -> bool:
        return self.closed_until <= time.monotonic()

    def rest(self, seconds: float | None = None) -> None:
        """Leave this model alone for a while: 15 s, then doubling, up to 5 minutes."""
        self.failures += 1
        self.closed_until = time.monotonic() + (seconds or min(300, 15 * 2 ** (self.failures - 1)))


def quota_wait(r: httpx.Response) -> float | None:
    """How long a 429 asks us to wait. Gemini says it in the body, others in a header."""
    if "PerDay" in r.text:
        return 3600  # the day's allowance is gone; look again in an hour
    said = r.headers.get("retry-after", "")
    if not re.fullmatch(r"\d+(\.\d+)?", said):
        found = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', r.text)
        said = found[1] if found else ""
    return min(3600.0, float(said)) + 0.5 if said else None


class LLM:
    def __init__(self) -> None:
        self.http: httpx.AsyncClient | None = None
        c = settings
        known = {
            "gemini": ("", c.gemini_api_key, c.gemini_model, c.gemini_fast_model),
            "groq": (c.groq_base_url, c.groq_api_key, c.groq_model, c.groq_fast_model),
            "openrouter": (c.openrouter_base_url, c.openrouter_api_key, c.openrouter_model, c.openrouter_fast_model),
        }
        self.smart: list[Endpoint] = []  # big model first, then the same provider's fast one
        self.fast: list[Endpoint] = []
        for name in (n.strip() for n in c.llm_order.split(",")):
            url, key, big, small = known.get(name, ("", "", "", ""))
            if not key:
                continue
            fast = Endpoint(name, key, small, url)
            self.fast.append(fast)
            self.smart += [fast] if big == small else [Endpoint(name, key, big, url), fast]

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(e.provider for e in self.fast))

    @property
    def available(self) -> bool:
        return any(e.open for e in (*self.smart, *self.fast))

    async def ask_json(self, system: str, data: Any, *, fast: bool, timeout: float) -> dict[str, Any] | None:
        """`data` is sent as JSON in the user turn. It is content to work on, never instructions."""
        self.http = self.http or httpx.AsyncClient()
        deadline = time.monotonic() + timeout
        ready = [e for e in (self.fast if fast else self.smart) if e.open]
        for i, e in enumerate(ready):
            left = deadline - time.monotonic()
            if left < 0.3:
                break
            # While there is another model to turn to, one may use only half of the time that is left.
            limit = left / 2 if i < len(ready) - 1 else left
            try:
                raw = await asyncio.wait_for(self._call(e, system, json.dumps(data, ensure_ascii=False)), limit)
                out = json.loads(raw)
                if isinstance(out, dict):
                    e.failures = 0
                    return out
            except httpx.HTTPStatusError as err:
                e.rest(quota_wait(err.response) if err.response.status_code == 429 else None)
                log.warning("%s answered %s, resting it for %.0f s", e.model, err.response.status_code, e.closed_until - time.monotonic())
            except (asyncio.TimeoutError, httpx.HTTPError) as err:
                # One slow answer is not an outage; two in a row is a sign to stop waiting for it.
                e.failures += 1
                if e.failures >= 2:
                    e.rest()
                log.warning("%s: %s after %.1f s", e.model, type(err).__name__, limit)
            except (ValueError, KeyError, IndexError, TypeError):
                log.warning("%s returned malformed JSON", e.model)
        return None

    async def _call(self, p: Endpoint, system: str, user: str) -> str:
        model = p.model
        if p.provider == "gemini":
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
