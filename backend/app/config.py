from __future__ import annotations

import hashlib
import logging
import os
import secrets
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("cricpulse")


def for_asyncpg(url: str) -> str:
    """A Postgres address as hosts hand it out, in the words of our driver, which says ssl where others say sslmode."""
    u = urlsplit(url)
    query = {{"sslmode": "ssl"}.get(k, k): v for k, v in parse_qsl(u.query) if k != "channel_binding"}
    return urlunsplit(("postgresql+asyncpg", u.netloc, u.path, urlencode(query), ""))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    env: str = "development"
    database_url: str = f"sqlite+aiosqlite:///{(ROOT / 'backend' / 'cricpulse.db').as_posix()}"
    redis_url: str = ""
    jwt_secret: str = ""
    token_days: int = 7
    admin_email: str = ""
    admin_password: str = ""

    ball_speed: float = Field(1.0, gt=0)  # 2 = twice as fast; tests use a large number
    keep_rounds: int = Field(4, ge=2)  # full matches kept in the database, per fixture
    guests_for: int = 12 * 3600  # seconds a guest without an account stays on the public leaderboard after playing
    replay_rounds: int = Field(2, ge=1)  # the newest of those, also held in memory for instant replay

    llm_order: str = "gemini,groq,openrouter"  # first configured provider that answers wins
    gemini_api_key: str = ""
    # Free limits decide the order. Reported in October 2026: the big Flash models 20 requests a day each,
    # Flash-Lite 500, Gemma 4 about 14,000. Yours are at https://aistudio.google.com/rate-limit
    # Questions send a whole match along, too much for Gemma's limit of words a minute; the rules stand in for them.
    gemini_models: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.6-flash"  # questions
    gemini_fast_models: str = "gemini-decision-2,gemini-decision-1,gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemma-4-26b-a4b-it"  # chat moderation
    gemini_story_models: str = "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite"  # innings summaries: few, so the better writers can take them
    # Not gemma-4-31b-it as well: on a busy evening it answered none of 30 calls in time, and each held up the line for 25 seconds.
    gemini_bulk_models: str = "gemma-4-26b-a4b-it"  # commentary
    # A second company, for when Google is overloaded or used up. In December 2026 its free plan allows 100 requests a day,
    # 10 a minute and 8,000 words or so a minute, for each model. That makes it a good spare and a poor first choice.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_second_model: str = "qwen/qwen3.8-27b"  # has a limit of its own, so it doubles what there is
    groq_fast_model: str = "openai/gpt-oss-20b"
    openrouter_api_key: str = ""
    openrouter_model: str = "openrouter/free"  # picks a free model by itself; 50 requests a day in all
    openrouter_fast_model: str = "openrouter/free"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Every ball has a line from the templates at once. Whose does the AI replace? "all" is what the assignment asks for,
    # "key" only the rare moments worth a thought, "off" none.
    commentary_ai: Literal["all", "key", "off"] = "all"
    commentary_every: float = (
        8  # seconds between calls to the bulk model while somebody looks; one call covers several balls
    )
    commentary_every_unwatched: float = 40
    # While somebody looks, quick models write the newest lines, first those that questions do not start with: the second
    # Flash-Lite (500 free calls a day) and Groq's two writers (100 each). So commentary may take this many calls at once,
    # and this many more over a day. Kept in the database.
    commentary_burst: int = 400
    commentary_calls_per_day: int = 650

    cricket_api_key: str = ""  # real scores beside the demo match; empty = that section is hidden
    cricket_api_url: str = "https://api.cricapi.com/v1/cricScore"
    cricket_calls_per_day: int = Field(95, ge=2)  # the free plan allows 100

    vapid_private_key: str = ""  # empty = generated once and kept in the database
    vapid_subject: str = "mailto:admin@example.com"

    web_dir: str = str(ROOT / "frontend" / "out")
    # Whose address counts for the rate limits. A visitor can write anything into X-Forwarded-For, and
    # proxies add to its end, so only the last entry, or a header the proxy always overwrites, is true.
    trust_proxy: bool = False  # there is a proxy in front: use the last X-Forwarded-For entry
    client_ip_header: str = "cf-connecting-ip" if os.environ.get("RENDER") else ""  # Render sits behind Cloudflare
    # Open sockets from one address. A whole hall of fans may share one router, but a script must not fill the server.
    sockets_per_address: int = 1500

    @model_validator(mode="after")
    def _check(self) -> Settings:
        if self.database_url.startswith(("postgres://", "postgresql://")):
            self.database_url = for_asyncpg(self.database_url)
        if not self.jwt_secret:
            if self.env == "production":
                raise ValueError("JWT_SECRET must be set when ENV=production")
            self.jwt_secret = secrets.token_hex(32)
            log.warning("JWT_SECRET is not set: sign-ins will not survive a restart")
        return self


settings = Settings()


def web_build() -> str:
    """Which build of the web app this server serves. A page that is still open from before notices, and reloads."""
    page = Path(settings.web_dir) / "index.html"
    return hashlib.sha256(page.read_bytes()).hexdigest()[:12] if page.is_file() else ""


WEB_BUILD = web_build()
