from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .bus import bus
from .config import settings
from .db import User, WriteSession, create_tables, engine
from .edge import Edge
from .hub import hub
from .routers import auth, matches, real, social, ws
from .security import hash_password
from .services import commentary, presence, push
from .services.live import handle_event, runners
from .services.llm import llm
from .services.real_scores import real_scores

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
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
    await create_tables()
    await ensure_admin()
    await push.setup()
    await bus.start(handle_event)
    tasks = []
    for r in runners.values():
        await r.load()
        writer = commentary.Commentator(r)
        r.after_ball = [writer.add, commentary.summarise, push.on_ball]
        tasks += [asyncio.create_task(r.run()), asyncio.create_task(writer.run())]
    tasks.append(asyncio.create_task(presence.run(list(runners))))
    await commentary.allowance.load()
    if llm.everyone:
        tasks.append(asyncio.create_task(llm.report()))
        log.info("AI models. Questions: %s. Moderation: %s. Commentary: %s", *(", ".join(e.model for e in group) or "none" for group in (llm.smart, llm.fast, llm.bulk)))
    log.info("ready. AI: %s. Events: %s. Real scores: %s", ", ".join(llm.names) or "off, using rules",
             "redis" if bus.redis else "in-process", real_scores.state)
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for r in runners.values():
        if r.leader:
            await r.release()  # let the next server take over at once
    await hub.close_all()
    await bus.stop()
    await llm.close()
    await engine.dispose()


app = FastAPI(title="CricPulse API", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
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
    return JSONResponse({"error": text if first["type"] == "value_error" else f"{field}: {text}" if field else text, "field": field}, 422)


@app.api_route("/api/health", methods=["GET", "HEAD"], tags=["health"])
async def health() -> dict:
    return {"status": "ok"}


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
    return ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self' ws: wss:; "
            f"script-src 'self' {' '.join(sorted(hashes))}; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")


POLICY = _policy()


def page_headers(path: str) -> list[tuple[bytes, bytes]]:
    if path.startswith("/api"):
        return [(b"cache-control", b"no-store")]
    if path.startswith("/_next/static"):
        return [(b"cache-control", b"public, max-age=31536000, immutable")]
    return [(b"cache-control", b"no-cache"), (b"content-security-policy", POLICY.encode())]


app.add_middleware(Edge, page_headers=page_headers)


def _files() -> dict[str, Path]:
    """Every page and asset by its address. A request is looked up here and never becomes a file name, so there
    is no address, however odd, long or full of dots, that reaches the disk."""
    found: dict[str, Path] = {}
    for file in WEB.rglob("*") if WEB.is_dir() else ():
        if file.is_file():
            name = file.relative_to(WEB).as_posix()
            found[name] = file
            if name.endswith(".html"):
                found[name.removesuffix(".html").removesuffix("index").rstrip("/")] = file
    return found


FILES = _files()


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def web(path: str):
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "No such endpoint")
    if file := FILES.get(path.strip("/")):
        return FileResponse(file)
    if "404" in FILES:
        return FileResponse(FILES["404"], 404)
    raise HTTPException(404, "Not found" if FILES else "The web app has not been built yet. Run `npm run build` in frontend/")
