from __future__ import annotations

import asyncio
import base64
import gc
import gzip
import hashlib
import logging
import mimetypes
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .answers import Health, Status
from .bus import bus
from .config import settings
from .db import User, WriteSession, close_connections, open_connections
from .edge import Edge
from .hub import hub
from .migrations import migrate
from .routers import auth, matches, real, social, ws
from .security import hash_password
from .services import accounts, commentary, presence, push, status
from .services.live import handle_event, runners
from .services.llm import llm
from .services.real_scores import real_scores

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


class Discreet(logging.Filter):
    """Who visits is nobody's business, so no addresses and no room codes in the log: the host keeps it for days, and the
    privacy page says otherwise. Health checks and sockets that come and go would only bury the lines worth reading."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "uvicorn.access" and isinstance(record.args, tuple):
            _, method, path, *rest = record.args
            record.args = ("-", method, str(path).partition("?")[0], *rest)
            return path != "/api/health"
        return not re.search(r'"WebSocket |^connection (open|closed)$', record.getMessage())


for name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(name).addFilter(Discreet())
log = logging.getLogger("cricpulse")


async def ensure_admin() -> None:
    if not (settings.admin_email and settings.admin_password):
        log.warning("ADMIN_EMAIL and ADMIN_PASSWORD are not set: there is no admin account")
        return
    email, hashed = settings.admin_email.strip().lower(), await hash_password(settings.admin_password)
    async with WriteSession() as s:
        user = (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user:
            user.role, user.password_hash = "admin", hashed
        else:
            s.add(User(email=email, name="Match admin", role="admin", password_hash=hashed))
        try:
            await s.commit()
        except IntegrityError:
            pass  # a second server started at the same moment


@asynccontextmanager
async def lifespan(_: FastAPI):
    await migrate()
    await open_connections()
    await ensure_admin()
    await push.setup()
    await bus.start(handle_event)
    for r in runners.values():
        await r.load()
    # A full garbage collection looks at every object, and nothing else moves meanwhile. The 140,000 that exist by now stay
    # for good, so they are left out. On 0.15 of a processor they alone stopped the match for 0.5 to 0.7 seconds, about once
    # a minute in a rush.
    gc.collect()
    gc.freeze()
    tasks = []
    for r in runners.values():
        writer = commentary.Commentator(r)
        r.after_ball = [writer.add, commentary.summarise, push.on_ball]
        tasks += [asyncio.create_task(r.run()), asyncio.create_task(writer.run())]
    tasks += [asyncio.create_task(presence.run(list(runners))), asyncio.create_task(accounts.run())]
    await commentary.allowance.load()
    if llm.everyone:
        tasks.append(asyncio.create_task(llm.report()))
        log.info(
            "AI models. Questions: %s. Moderation: %s. Commentary: %s. Summaries: %s",
            *(", ".join(e.model for e in group) or "none" for group in (llm.smart, llm.fast, llm.bulk, llm.story)),
        )
    log.info(
        "ready. AI: %s. Events: %s. Real scores: %s",
        ", ".join(llm.names) or "off, using rules",
        "redis" if bus.redis else "in-process",
        real_scores.state,
    )
    yield
    gc.unfreeze()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for r in runners.values():
        if r.leader:
            await r.release()  # let the next server take over at once
    await hub.close_all()
    await bus.stop()
    await llm.close()
    await close_connections()


ABOUT = """Live matches, over predictions, chat, rooms and questions about the match.

**Signing in.** `signup`, `login` and `guest` answer with a token. Send it as `Authorization: Bearer <token>`.

**Errors** are always `{"error": "..."}`, in words that can be shown to a fan.

**Live balls** come over a WebSocket: `/ws?matchId=demo&since=<seq>`. It sends every ball after `since`, in order and without gaps, and
then goes on live. Without `since` it starts with the next ball, and `since=0` is the whole match being played. Every message is JSON with a `type`:

| From the server | |
|---|---|
| `hello` | The first message: `since`, `lastSeq`, `firstStoredSeq`, `serverTime`, and the `build` of the web app |
| `ball` | The schema `Ball` below |
| `commentary` | `lines`: `seq`, `text` and `source`. The AI's line replaces the one its ball came with |
| `settled` | An over has ended: `runs`, `bucket`, and the new `leaderboard` |
| `summary` | The card at the end of an innings |
| `chat`, `chat_removed` | A `message`, or the `id` of one that was taken down |
| `viewers` | `count` |
| `pong` | The answer to a ping, with `serverTime` |
| `bye` | This server is stopping: connect again with your last `seq` |

| From the client, all optional | |
|---|---|
| `{"type": "ping", "t": 123}` | To measure the delay |
| `{"type": "auth", "token": "..."}` | To hear the chat of your private rooms |
| `{"type": "look", "on": false}` | Nobody is looking at this tab. It then gets every ball, but no quick AI |
"""
app = FastAPI(
    title="CricPulse API",
    description=ABOUT,
    version="1.1.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
# Auth is a bearer header and never a cookie, so open CORS gives other sites nothing.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(StarletteHTTPException)  # FastAPI's own, and the router's 404 and 405
async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
    return JSONResponse({"error": e.detail}, e.status_code, headers=e.headers)


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
    first = e.errors()[0]
    field = ".".join(str(x) for x in first["loc"][1:])
    text = first["msg"].removeprefix("Value error, ")
    return JSONResponse(
        {"error": text if first["type"] == "value_error" else f"{field}: {text}" if field else text, "field": field},
        422,
    )


@app.head("/api/health", include_in_schema=False)
@app.get("/api/health", tags=["health"], response_model=None, responses={200: {"model": Health}})
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/status", tags=["health"], response_model=None, responses={200: {"model": Status}})
async def about_this_server() -> dict:
    """Which AI models do the work, and what the checks did not let them say."""
    return status.view()


for module in (auth, matches, real, social, ws):
    app.include_router(module.router)


# ---- the web app (a static export served from the same origin) ----------------
WEB = Path(settings.web_dir).resolve()


def _policy() -> str:
    """Allow exactly the inline scripts Next.js wrote at build time, by hash."""
    hashes = set()
    for page in WEB.rglob("*.html") if WEB.is_dir() else ():
        for script in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", page.read_text("utf-8"), re.S):
            hashes.add("'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'")
    return (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self' ws: wss:; "
        f"script-src 'self' {' '.join(sorted(hashes))}; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'"
    )


POLICY = _policy()
mimetypes.add_type("text/javascript", ".js")  # Windows may think otherwise
mimetypes.add_type("font/woff2", ".woff2")


def page_headers(path: str) -> list[tuple[bytes, bytes]]:
    if path.startswith("/api"):
        return [(b"cache-control", b"no-store")]
    if path.startswith("/_next/static"):
        return [(b"cache-control", b"public, max-age=31536000, immutable")]
    return [(b"cache-control", b"no-cache"), (b"content-security-policy", POLICY.encode())]


app.add_middleware(Edge, page_headers=page_headers)


class Asset:
    """One file of the web app, read and compressed once and then served from memory. Gzipping half a megabyte
    of scripts again for every visitor would hold up the balls on a small server."""

    def __init__(self, file: Path) -> None:
        self.body = file.read_bytes()
        self.kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.etag = f'"{hashlib.sha256(self.body).hexdigest()[:20]}"'
        small = (
            gzip.compress(self.body, 9)
            if len(self.body) > 500 and not self.kind.startswith(("image/png", "font/"))
            else self.body
        )
        self.zipped = small if len(small) < len(self.body) * 0.9 else None

    def answer(self, request: Request, status: int = 200) -> Response:
        headers = {"ETag": self.etag, "Vary": "Accept-Encoding"}
        if status == 200 and self.etag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        if self.zipped and "gzip" in request.headers.get("accept-encoding", ""):
            return Response(self.zipped, status, {**headers, "Content-Encoding": "gzip"}, self.kind)
        return Response(self.body, status, {**headers, "Content-Encoding": "identity"}, self.kind)


def _assets() -> dict[str, Asset]:
    """Every page and asset by its address. A request is looked up here and never becomes a file name, so there
    is no address, however odd, long or full of dots, that reaches the disk."""
    found: dict[str, Asset] = {}
    for file in WEB.rglob("*") if WEB.is_dir() else ():
        if file.is_file():
            name = file.relative_to(WEB).as_posix()
            found[name] = asset = Asset(file)
            if name.endswith(".html"):
                found[name.removesuffix(".html").removesuffix("index").rstrip("/")] = asset
    return found


ASSETS = _assets()


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def web(path: str, request: Request) -> Response:
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "No such endpoint")
    if asset := ASSETS.get(path.strip("/")):
        return asset.answer(request)
    if "404" in ASSETS:
        return ASSETS["404"].answer(request, 404)
    raise HTTPException(
        404, "Not found" if ASSETS else "The web app has not been built yet. Run `npm run build` in frontend/"
    )
