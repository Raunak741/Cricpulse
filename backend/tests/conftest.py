"""Contract tests talk to a real server over HTTP and WebSocket.

Set BASE_URL (and ADMIN_EMAIL / ADMIN_PASSWORD) to run them against a deployment.
"""

import asyncio
import contextlib
import hashlib
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import asyncpg
import httpx
import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
NO_AI = {
    "GEMINI_API_KEY": "",
    "GROQ_API_KEY": "",
    "OPENROUTER_API_KEY": "",
    "CRICKET_API_KEY": "",
}  # nothing outside this machine
os.environ.update(
    {
        **NO_AI,
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "REDIS_URL": "",
        "JWT_SECRET": "unit-tests-only-0123456789abcdef-xyz",
    }
)
ADMIN = ("admin@test.dev", "admin-test-1")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def database_url(db: Path) -> str:
    """SQLite by default. With TEST_POSTGRES=postgresql://user@host:port, a Postgres database per test server."""
    base = os.environ.get("TEST_POSTGRES")
    if not base:
        return f"sqlite+aiosqlite:///{db.as_posix()}"
    name = "t_" + hashlib.sha1(str(db).encode()).hexdigest()[:16]

    async def create():
        c = await asyncpg.connect(base + "/postgres")
        if not await c.fetchval("select 1 from pg_database where datname = $1", name):
            await c.execute(f"create database {name}")
        await c.close()

    asyncio.run(create())
    return f"{base}/{name}"


class Server:
    def __init__(self, db: Path, **env: str):
        self.port, self.db = free_port(), db
        self.url = f"http://127.0.0.1:{self.port}"
        self.log = open(db.with_name(f"{self.port}.log"), "w+")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app", "--port", str(self.port), "--log-level", env.pop("LOG_LEVEL", "warning")],
            cwd=BACKEND,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            env={
                **os.environ,
                **NO_AI,
                "DATABASE_URL": database_url(db),
                "ADMIN_EMAIL": ADMIN[0],
                "ADMIN_PASSWORD": ADMIN[1],
                "JWT_SECRET": "tests-only-0123456789abcdef-0123456789",
                "REDIS_URL": "",
                **env,
            },
        )
        for _ in range(120):
            try:
                if httpx.get(self.url + "/api/health").status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        self.stop()
        self.log.seek(0)
        raise RuntimeError("server did not start:\n" + self.log.read())

    def stop(self) -> None:
        if os.environ.get("COVERAGE"):  # what a server has run is only written down if it may finish
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(10)
        self.proc.kill()
        self.proc.wait()


@pytest.fixture(scope="module")
def server(tmp_path_factory, request):
    if os.environ.get("BASE_URL"):
        yield type("Remote", (), {"url": os.environ["BASE_URL"].rstrip("/")})
        return
    s = Server(tmp_path_factory.mktemp("db") / "test.db", BALL_SPEED=getattr(request.module, "BALL_SPEED", "5"))
    yield s
    s.stop()


MADE = []  # every account that the tests have made


class Fan:
    """A fan with an account. Nobody can have an address at example.com, so the app knows it for a test's."""

    def __init__(self, url: str, name: str = "Test fan", at: str = "example.com"):
        self.email, self.password = f"{uuid.uuid4().hex[:12]}@{at}", "password123"
        r = httpx.post(url + "/api/auth/signup", json={"email": self.email, "password": self.password, "name": name})
        assert r.status_code == 201, r.text
        self.token, self.user = r.json()["token"], r.json()["user"]
        self.http = httpx.Client(base_url=url, headers={"Authorization": f"Bearer {self.token}"}, timeout=10)
        MADE.append(self)


@pytest.fixture(scope="session", autouse=True)
def nothing_left_behind():
    """On a deployment the accounts of the tests are deleted when they are done. Servers of our own go with their database."""
    yield
    if os.environ.get("BASE_URL"):
        for f in MADE:
            f.http.post("/api/auth/delete-account", json={"password": f.password}, timeout=60)


@pytest.fixture
def fan(server):
    return Fan(server.url)


@pytest.fixture(scope="module")
def admin(server):
    email, password = os.environ.get("ADMIN_EMAIL", ADMIN[0]), os.environ.get("ADMIN_PASSWORD", ADMIN[1])
    r = httpx.post(server.url + "/api/auth/login", json={"email": email, "password": password})
    if r.status_code != 200:
        pytest.skip("no admin account on this server")
    return httpx.Client(base_url=server.url, headers={"Authorization": f"Bearer {r.json()['token']}"}, timeout=10)
