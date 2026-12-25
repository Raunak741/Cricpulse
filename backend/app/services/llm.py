"""One small function over several LLM providers: `ask_json`.

It returns parsed JSON or None. None is normal (no key, quota used up, slow, malformed) and every
caller has a rule-based answer ready, so the AI can fail completely without a fan noticing more than
plainer wording. When a provider refuses to touch the text at all, the answer is `BLOCKED`.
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
GOOGLE = "https://generativelanguage.googleapis.com/v1beta"
BLOCKED = {"blocked": True}
REFUSALS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}
REFUSED = re.compile(r'"code":\s*"(safety|prohibited_content|blocklist|content_blocked|jailbreak)"', re.I)


class Blocked(Exception):
    """The provider's own filter stopped the text before the model could judge it."""


@dataclass
class Endpoint:
    """One model at one provider. Each has its own breaker: a busy model must not silence the others."""

    provider: str
    key: str
    model: str
    base_url: str = ""
    closed_until: float = 0
    failures: int = 0
    refused: bool = False  # out of quota, bad key or unknown model: asking again soon is pointless
    longest: float = 60  # the longest rest after being busy or slow
    # Not every model takes every option. Found out from its first complaint, then remembered.
    json_mode: bool = True
    system_role: bool = True
    thinking: bool = True
    # since the server started
    good: int = 0
    bad: int = 0
    seconds: float = 0

    @property
    def open(self) -> bool:
        return self.closed_until <= time.monotonic()

    @property
    def small(self) -> bool:
        """Its free limit counts words by the minute, so it gets the short version of what there is to read."""
        return self.provider != "gemini" or "gemma" in self.model

    @property
    def decides(self) -> bool:
        """A decision model: it writes nothing, it only says how likely the answer to a yes/no question is yes."""
        return self.model.startswith("gemini-decision")

    def rest(self, seconds: float | None = None, *, refused: bool = False) -> None:
        """Leave this model alone for a while: 4 s, then doubling, up to `longest`."""
        self.failures += 1
        self.refused = refused
        self.closed_until = time.monotonic() + (seconds or min(self.longest, 4 * 2 ** (self.failures - 1)))

    def adapt(self, complaint: str) -> bool:
        """True if the complaint is about an option we can do without."""
        for option, pattern in (
            ("json_mode", r"json mode|response.?mime|response_format"),
            ("system_role", r"(developer|system).{0,3}instruction"),
            ("thinking", r"thinking"),
        ):
            if getattr(self, option) and re.search(pattern, complaint, re.I):
                setattr(self, option, False)
                return True
        return False


def next_hour(now: float) -> float:
    """Seconds until just after the next full hour. A day's allowance is renewed on the hour somewhere in the world
    (Google's at midnight in California), so once an hour is often enough to look, if it is at the right minute."""
    return 3600 - now % 3600 + 60


def quota_wait(r: httpx.Response) -> float | None:
    """How long a 429 asks us to wait. Gemini says it in the body, others in a header."""
    if "PerDay" in r.text:
        return next_hour(time.time())  # the day's allowance is gone
    said = r.headers.get("retry-after", "")
    if not re.fullmatch(r"\d+(\.\d+)?", said):
        found = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', r.text)
        if not found and re.search(r"per.day", r.text, re.I):
            return next_hour(time.time())
        said = found[1] if found else ""
    return min(3600.0, float(said)) + 0.5 if said else None


def parse(text: str) -> Any:
    """JSON, also when the model wraps it in a code fence or a sentence."""
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise
        return json.loads(text[start : end + 1])


def _list(names: str) -> list[str]:
    return [n.strip() for n in names.split(",") if n.strip()]


def in_turn(providers: list[list[Endpoint]]) -> list[Endpoint]:
    """One list out of each provider's own. The second to be asked belongs to another company, because when
    one model of a company is down the others often are as well. A provider's rank costs half a place."""
    ranked = [(place + rank / 2, e) for rank, models in enumerate(providers) for place, e in enumerate(models)]
    return [e for _, e in sorted(ranked, key=lambda x: x[0])]


class LLM:
    def __init__(self) -> None:
        self.http: httpx.AsyncClient | None = None
        c = settings
        known = {
            "gemini": (
                "",
                c.gemini_api_key,
                _list(c.gemini_models),
                _list(c.gemini_fast_models),
                _list(c.gemini_bulk_models),
                _list(c.gemini_story_models),
            ),
            "groq": (
                c.groq_base_url,
                c.groq_api_key,
                [c.groq_model, c.groq_second_model, c.groq_fast_model],
                [c.groq_fast_model, c.groq_second_model],
                [],
                [c.groq_model, c.groq_second_model],
            ),
            "openrouter": (
                c.openrouter_base_url,
                c.openrouter_api_key,
                [c.openrouter_model],
                [c.openrouter_fast_model],
                [],
                [c.openrouter_model],
            ),
        }
        jobs: list[list[list[Endpoint]]] = [[], [], [], []]
        for name in _list(c.llm_order):
            url, key, *models = known.get(name, ("", "", [], [], [], []))
            if not key.strip():
                continue
            made = {
                m: Endpoint(name, key.strip(), m, url) for job in models for m in job
            }  # shared, so a model's troubles are known everywhere
            for job, mine in zip(jobs, models, strict=True):
                job.append([made[m] for m in dict.fromkeys(mine)])
        self.smart = in_turn(jobs[0])  # questions, best first
        self.fast = in_turn(jobs[1])  # chat moderation, where a fan is waiting
        self.bulk = in_turn(jobs[2])  # commentary: free limits high enough for every ball of the day
        self.story = in_turn(jobs[3])  # innings summaries: a few a day, so they leave the questions' models alone
        # The newest lines of commentary while somebody looks: models that answer within two seconds, few times a day. First a
        # small Gemini that questions do not start with, then another company's writers (its smallest model took the bowler for
        # the batter), of which questions need the first more, and the others only if all of these are gone.
        small = [e for e in self.fast if e.provider != "groq" and e not in self.bulk and not e.decides]
        writers = [e for m in (c.groq_second_model, c.groq_model) for e in self.smart if e.model == m]
        self.loan = sorted(
            [*small, *writers], key=lambda e: (e.provider == "openrouter", e in self.smart[:1], e in writers)
        )
        for e in self.bulk:  # nobody waits for these, and "overloaded" is over in seconds as often as not: keep trying
            e.longest = 3

    @property
    def everyone(self) -> list[Endpoint]:
        return list({id(e): e for e in (*self.smart, *self.fast, *self.bulk, *self.story)}.values())

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(e.provider for e in self.everyone))

    @staticmethod
    def ready(models: list[Endpoint]) -> bool:
        """Some model can be asked right now."""
        return any(e.open for e in models)

    @staticmethod
    def worth_a_try(models: list[Endpoint]) -> bool:
        """Some model is ready, or was merely busy a moment ago. For when a fan is waiting."""
        return any(e.open or not e.refused for e in models)

    async def ask_json(
        self,
        system: str,
        data: Any,
        *,
        use: list[Endpoint],
        timeout: float,
        hedge: float = 1.5,
        questions: tuple[str, dict[str, Any]] | None = None,
        brief: Any = None,
        room: int = 2048,
        by: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """`data` is sent as JSON in the user turn. It is content to work on, never instructions.

        `brief` is a shorter version of it for models with a small limit, and `room` the most tokens the answer
        may take: some providers count that as used before the answer is written. The name of the model that
        answered is added to `by`.

        `questions` is the same task as (text, yes/no questions about it), for decision models. They answer
        {"scores": {name: probability}}.

        Models are asked in order. If one fails, or has not answered within `hedge` seconds, the next is
        asked as well, and the first good answer wins. A stuck model costs a moment, not the whole wait.
        """
        # Google's connection is kept open between calls: on a small server a new TLS handshake is the dear part.
        self.http = self.http or httpx.AsyncClient(limits=httpx.Limits(max_connections=20, keepalive_expiry=90))
        use = [e for e in use if questions or not e.decides]
        queue = [e for e in use if e.open] or [e for e in use if not e.refused]
        user = json.dumps(data, ensure_ascii=False)
        short = json.dumps(brief, ensure_ascii=False) if brief is not None else user
        deadline = time.monotonic() + timeout
        running: dict[asyncio.Task, Endpoint] = {}
        try:
            while (left := deadline - time.monotonic()) > 0.05 and (queue or running):
                if queue:
                    e = queue.pop(0)
                    running[
                        asyncio.create_task(self._attempt(e, system, short if e.small else user, questions, room))
                    ] = e
                done, _ = await asyncio.wait(
                    running, timeout=min(left, hedge) if queue else left, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done:
                    e = running.pop(t)
                    if (out := t.result()) is not None:
                        if by is not None:
                            by.append(e.model)
                        return out
            return None
        finally:
            for t, e in running.items():
                t.cancel()
                e.failures += 1  # too slow to be useful
                e.bad += 1
                if e.failures >= 3:
                    e.rest(e.longest)
                    log.warning("%s keeps being too slow, resting it for %.0f s", e.model, e.longest)

    async def _attempt(
        self, e: Endpoint, system: str, user: str, questions: tuple[str, dict[str, Any]] | None, room: int
    ) -> dict[str, Any] | None:
        began = time.monotonic()
        try:
            while True:
                try:
                    out = (
                        await self._decide(e, *questions)
                        if questions and e.decides
                        else parse(await self._call(e, system, user, room))
                    )
                    break
                except httpx.HTTPStatusError as err:
                    if err.response.status_code == 400 and REFUSED.search(err.response.text):
                        raise Blocked from None
                    if err.response.status_code != 400 or not e.adapt(err.response.text):
                        raise
                    log.info(
                        "%s does without one option from now on: %s", e.model, " ".join(err.response.text.split())[:160]
                    )
            if isinstance(out, dict):
                e.failures, e.refused = 0, False
                e.good += 1
                e.seconds += time.monotonic() - began
                return out
        except Blocked:
            e.failures, e.refused = 0, False
            return BLOCKED
        except httpx.HTTPStatusError as err:
            code = err.response.status_code
            if code == 429:
                e.rest(quota_wait(err.response) or 30, refused=True)
            elif code == 413 or "json_validate_failed" in err.response.text:
                pass  # this one was too long, or came out garbled. That says nothing about the next
            elif code < 500:
                e.rest(600, refused=True)  # wrong key or model name: only a person can fix it
            else:
                e.rest()
            log.warning(
                "%s answered %s, resting it for %.0f s", e.model, code, max(0, e.closed_until - time.monotonic())
            )
        except httpx.HTTPError as err:
            e.rest()
            log.warning("%s: %s", e.model, type(err).__name__)
        except (ValueError, KeyError, IndexError, TypeError):
            log.warning("%s returned malformed JSON", e.model)
        e.bad += 1
        return None

    async def _decide(self, e: Endpoint, text: str, questions: dict[str, Any]) -> dict[str, Any]:
        assert self.http
        r = await self.http.post(
            f"{GOOGLE}/decisions",
            headers={"x-goog-api-key": e.key},
            timeout=30,
            json={"model": e.model, "input": text, "questions": questions},
        )
        r.raise_for_status()
        return {"scores": {name: float(a["noul"]) for name, a in r.json()["answers"].items()}}

    async def _call(self, e: Endpoint, system: str, user: str, room: int) -> str:
        assert self.http
        if not e.system_role:
            user = f"{system}\n\n{user}"
        if e.provider == "gemini":
            options: dict[str, Any] = {"maxOutputTokens": 2048}
            if e.json_mode:
                options["responseMimeType"] = "application/json"
            if e.thinking:  # "minimal" is as good as off
                options["thinkingConfig"] = {
                    "thinkingLevel": "minimal" if "lite" in e.model or "gemma" in e.model else "low"
                }
            body: dict[str, Any] = {
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": options,
            }
            if e.system_role:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            r = await self.http.post(
                f"{GOOGLE}/models/{e.model}:generateContent", headers={"x-goog-api-key": e.key}, timeout=30, json=body
            )
            r.raise_for_status()
            reply = r.json()
            first = (reply.get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in first.get("content", {}).get("parts", []) if not p.get("thought"))
            if not text and (
                reply.get("promptFeedback", {}).get("blockReason") or first.get("finishReason") in REFUSALS
            ):
                raise Blocked
            return text
        body = {
            "model": e.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]
            if e.system_role
            else [{"role": "user", "content": user}],
            "max_tokens": room,
        }
        if e.json_mode:
            body["response_format"] = {"type": "json_object"}
        if effort := next((how for name, how in (("gpt-oss", "low"), ("qwen", "none")) if name in e.model), None):
            body["reasoning_effort"] = effort  # these jobs need no long thinking, and it counts against the limit
        r = await self.http.post(
            f"{e.base_url}/chat/completions", headers={"Authorization": f"Bearer {e.key}"}, timeout=30, json=body
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    async def report(self, every: float = 600) -> None:
        """A line in the log now and then: which models are doing the work, and how well."""
        before: dict[int, tuple[int, int, float]] = {}
        while True:
            await asyncio.sleep(every)
            said = []
            for e in self.everyone:
                was = before.get(id(e), (0, 0, 0.0))
                good, bad, seconds = e.good - was[0], e.bad - was[1], e.seconds - was[2]
                before[id(e)] = e.good, e.bad, e.seconds
                if good or bad:
                    took, rests = f", {seconds / good:.1f} s each" if good else "", "" if e.open else ", resting"
                    said.append(f"{e.model} {good} good, {bad} failed{took}{rests}")
            if said:
                log.info("AI in the last %.0f minutes: %s", every / 60, "; ".join(said))

    async def close(self) -> None:
        if self.http:
            await self.http.aclose()


llm = LLM()
