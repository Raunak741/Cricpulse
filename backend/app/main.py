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

from .bus import bus
from .config import settings
from .db import User, WriteSession, create_tables, engine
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
    log.info("ready. AI: %s. Events: %s. Real scores: %s", ", ".join(llm.names) or "off, using rules",
             "redis" if bus.redis else "in-process", "on" if real_scores.on else "off")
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


@app.exception_handler(HTTPException)
async def http_error(_: Request, e: HTTPException) -> JSONResponse:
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


@app.middleware("http")
async def headers(request: Request, call_next):
    res = await call_next(request)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api"):
        res.headers.setdefault("Cache-Control", "no-store")
    elif request.url.path.startswith("/_next/static"):
        res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        res.headers["Cache-Control"] = "no-cache"
        res.headers["Content-Security-Policy"] = POLICY
    return res


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def web(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "No such endpoint")
    target = (WEB / path).resolve()
    if not target.is_relative_to(WEB):
        raise HTTPException(404, "Not found")
    for candidate in (target, target / "index.html", target.with_name(target.name + ".html") if path else target):
        if candidate.is_file():
            return FileResponse(candidate)
    if (WEB / "404.html").is_file():
        return FileResponse(WEB / "404.html", 404)
    raise HTTPException(404, "The web app has not been built yet. Run `npm run build` in frontend/")
