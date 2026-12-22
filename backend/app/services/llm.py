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
    refused: bool = False  # out of quota, bad key or unknown model: asking again soon is pointless

    @property
    def open(self) -> bool:
        return self.closed_until <= time.monotonic()

    def rest(self, seconds: float | None = None, *, refused: bool = False) -> None:
        """Leave this model alone for a while: 4 s, then doubling, up to a minute."""
        self.failures += 1
        self.refused = refused
        self.closed_until = time.monotonic() + (seconds or min(60, 4 * 2 ** (self.failures - 1)))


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
            "gemini": ("", c.gemini_api_key, c.gemini_model, c.gemini_fast_model, c.gemini_spare_models),
            "groq": (c.groq_base_url, c.groq_api_key, c.groq_model, c.groq_fast_model, ""),
            "openrouter": (c.openrouter_base_url, c.openrouter_api_key, c.openrouter_model, c.openrouter_fast_model, ""),
        }
        self.smart: list[Endpoint] = []  # for questions: the big model, then faster ones
        self.fast: list[Endpoint] = []   # for commentary and moderation: small models only
        for name in (n.strip() for n in c.llm_order.split(",")):
            url, key, big, small, spares = known.get(name, ("", "", "", "", ""))
            if not key:
                continue
            made = {m: Endpoint(name, key, m, url) for m in dict.fromkeys([big, small, *(x.strip() for x in spares.split(",") if x.strip())])}
            self.smart += made.values()
            self.fast += [e for m, e in made.items() if m == small or (m != big and "lite" in m)]

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(e.provider for e in self.fast))

    @property
    def available(self) -> bool:
        """Some model is ready right now."""
        return any(e.open for e in (*self.smart, *self.fast))

    @property
    def worth_a_try(self) -> bool:
        """Some model is ready, or was merely busy a moment ago. Used when a fan is waiting."""
        return any(e.open or not e.refused for e in (*self.smart, *self.fast))

    async def ask_json(self, system: str, data: Any, *, fast: bool, timeout: float, hedge: float = 1.5) -> dict[str, Any] | None:
        """`data` is sent as JSON in the user turn. It is content to work on, never instructions.

        Models are asked in order. If one fails, or has not answered within `hedge` seconds, the next is
        asked as well, and the first good answer wins. A stuck model costs a moment, not the whole wait.
        """
        self.http = self.http or httpx.AsyncClient()
        models = self.fast if fast else self.smart
        queue = [e for e in models if e.open] or [e for e in models if not e.refused]
        user = json.dumps(data, ensure_ascii=False)
        deadline = time.monotonic() + timeout
        running: dict[asyncio.Task, Endpoint] = {}
        try:
            while (left := deadline - time.monotonic()) > 0.05 and (queue or running):
                if queue:
                    e = queue.pop(0)
                    running[asyncio.create_task(self._attempt(e, system, user))] = e
                done, _ = await asyncio.wait(running, timeout=min(left, hedge) if queue else left, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    del running[t]
                    if (out := t.result()) is not None:
                        return out
            return None
        finally:
            for t, e in running.items():
                t.cancel()
                e.failures += 1  # too slow to be useful
                if e.failures >= 3:
                    e.rest(60)
                    log.warning("%s keeps being too slow, resting it for 60 s", e.model)

    async def _attempt(self, e: Endpoint, system: str, user: str) -> dict[str, Any] | None:
        try:
            out = json.loads(await self._call(e, system, user))
            if isinstance(out, dict):
                e.failures, e.refused = 0, False
                return out
        except httpx.HTTPStatusError as err:
            code = err.response.status_code
            if code == 429:
                e.rest(quota_wait(err.response) or 30, refused=True)
            elif code < 500:
                e.rest(600, refused=True)  # wrong key or model name: only a person can fix it
            else:
                e.rest()
            log.warning("%s answered %s, resting it for %.0f s", e.model, code, e.closed_until - time.monotonic())
        except httpx.HTTPError as err:
            e.rest()
            log.warning("%s: %s", e.model, type(err).__name__)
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
