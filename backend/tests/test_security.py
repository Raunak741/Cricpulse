"""What a hostile or broken client can and cannot do."""

import asyncio
import base64
import json
import re
import time
import uuid

import httpx
import pytest
import websockets
from conftest import ADMIN, Fan, Server

from app.text import clean

NUL = "\\u0000"
PATIENT = {"timeout": 20}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    site = tmp_path_factory.mktemp("site")  # a small web app of our own, so this also runs where none was built
    for name in ("index.html", "404.html", "manifest.json", "sw.js"):
        (site / name).write_text("<script>1</script>" if name == "index.html" else name)
    (site / "big.js").write_text("let a = 1;\n" * 400, newline="\n")
    s = Server(tmp_path_factory.mktemp("sec") / "s.db", TRUST_PROXY="true", CLIENT_IP_HEADER="", WEB_DIR=str(site))
    yield s
    s.stop()


def login(url, email, password="wrong-password", **headers):
    return httpx.post(
        url + "/api/auth/login", json={"email": email, "password": password}, headers=headers, **PATIENT
    ).status_code


def someone():
    return f"{uuid.uuid4().hex[:12]}@example.com"


# ---- guessing passwords ------------------------------------------------------------
def test_lying_about_the_address_does_not_help(server):
    """X-Forwarded-For starts with whatever the visitor sent. A proxy adds the true address at the end."""
    email = someone()
    codes = [
        login(
            server.url,
            email,
            **{
                "X-Forwarded-For": f"10.9.8.{i}, 203.0.113.7",
                "CF-Connecting-IP": f"10.1.1.{i}",
                "X-Real-IP": f"10.2.2.{i}",
            },
        )
        for i in range(12)
    ]
    assert codes == [401] * 10 + [429] * 2
    assert login(server.url, email, **{"X-Forwarded-For": "203.0.113.8"}) == 401, "somebody else is not locked out"


def test_guesses_spread_over_many_addresses_are_limited_too(server):
    email = someone()
    codes = [login(server.url, email, **{"X-Forwarded-For": f"198.51.100.{i // 9}"}) for i in range(104)]
    assert codes[:100] == [401] * 100 and set(codes[100:]) == {429}


def test_only_wrong_passwords_count(server):
    f = Fan(server.url)
    assert [login(server.url, f.email, f.password) for _ in range(25)] == [200] * 25
    assert [login(server.url, f.email) for _ in range(11)] == [401] * 10 + [429]


def test_the_header_a_trusted_edge_writes_wins(tmp_path):
    """As on Render: Cloudflare overwrites CF-Connecting-IP, so it is believed and the rest is not."""
    s = Server(tmp_path / "cf.db", TRUST_PROXY="true", CLIENT_IP_HEADER="cf-connecting-ip")
    try:
        email = someone()
        assert [
            login(s.url, email, **{"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": f"1.1.1.{i}, 2.2.2.{i}"})
            for i in range(11)
        ] == [401] * 10 + [429]
        assert login(s.url, email, **{"CF-Connecting-IP": "203.0.113.10"}) == 401
    finally:
        s.stop()


# ---- text that is not text -----------------------------------------------------------
def test_invisible_characters_never_reach_the_database(server):
    """Postgres refuses NUL, and every one of these used to be an error 500 on the live app."""
    f = Fan(server.url)
    send = lambda path, body: httpx.post(
        server.url + path,
        content=body.encode(),
        headers={"Authorization": f"Bearer {f.token}", "Content-Type": "application/json"},
        **PATIENT,
    )
    code = send("/api/rooms", '{"name": "Room%s 1"}' % NUL).json()["room"]["code"]
    for path, body, want in [
        ("/api/auth/guest", '{"name": "A%sB"}' % NUL, 201),
        ("/api/auth/guest", '{"name": "%s"}' % NUL, 422),
        ("/api/auth/guest", '{"name": "\\u200b\\u202e"}', 422),
        ("/api/auth/signup", '{"email": "a%sb@example.com", "password": "password123", "name": "X"}' % NUL, 422),
        ("/api/auth/signup", '{"email": "%s", "password": "pass%sword", "name": "X"}' % (someone(), NUL), 201),
        ("/api/auth/login", '{"email": "a%sb@example.com", "password": "x"}' % NUL, 401),
        ("/api/matches/demo/chat", '{"text": "hi%sthere", "room": "%s"}' % (NUL, code), 201),
        ("/api/matches/demo/chat", '{"text": "%s\\u200b"}' % NUL, 422),
        ("/api/matches/demo/chat", '{"text": "hi", "room": "AB%sCDE"}' % NUL, 422),
        ("/api/rooms/join", '{"code": "AB%sCDE"}' % NUL, 422),
        ("/api/matches/demo/ask", '{"question": "who is the top%s scorer"}' % NUL, 200),
        ("/api/matches/demo/ask", '{"question": "%s"}' % NUL, 422),
        (
            "/api/matches/demo/push",
            '{"endpoint": "https://fcm.googleapis.com/%s", "keys": {"p256dh": "a", "auth": "b"}}' % NUL,
            422,
        ),
        (
            "/api/matches/demo/push",
            '{"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "a%s", "auth": "b"}}' % NUL,
            422,
        ),
        ("/api/matches/demo/chat", '{"text": "half \\ud800 pair"}', 422),
    ]:
        r = send(path, body)
        assert r.status_code == want, (path, body, r.status_code, r.text)
    for path in (
        "/api/matches/demo/chat?room=%00%00%00%00%00%00",
        "/api/matches/demo/leaderboard?room=AB%00CDE",
        "/api/matches/de%00mo",
        "/a%00b",
    ):
        assert httpx.get(server.url + path, headers={"Authorization": f"Bearer {f.token}"}, **PATIENT).status_code in (
            404,
            422,
        ), path


def test_no_address_reaches_the_disk(server):
    for path in (
        "/a%00b",
        "/" + "x" * 5000,
        "/..%2f..%2fbackend/app/config.py",
        "/%2e%2e/%2e%2e/.env",
        "/%5c%5cserver%5cshare",
        "/.git/config",
        "/%ff%fe",
        "/con",
        "/icon.svg%00.png",
        "/_next/static/%2e%2e/%2e%2e/x",
    ):
        r = httpx.get(server.url + path, **PATIENT)
        assert r.status_code == 404 and "SECRET" not in r.text, path
    for path in ("/", "/index.html", "/manifest.json", "/sw.js", "/?room=ABC123"):
        assert httpx.get(server.url + path, **PATIENT).status_code == 200, path


def test_pages_are_compressed_once_and_not_sent_again_when_unchanged(server):
    big = httpx.get(server.url + "/big.js", **PATIENT)
    assert (
        big.headers["content-encoding"] == "gzip"
        and big.headers["content-type"].startswith("text/javascript")
        and big.text == "let a = 1;\n" * 400
    )
    plain = httpx.get(server.url + "/big.js", headers={"Accept-Encoding": "identity"}, **PATIENT)
    assert plain.text == big.text and "content-encoding" not in plain.headers
    again = httpx.get(server.url + "/big.js", headers={"If-None-Match": big.headers["etag"]}, **PATIENT)
    assert again.status_code == 304 and not again.content
    assert httpx.head(server.url + "/", **PATIENT).status_code == 200


def test_clean_keeps_what_people_really_type():
    assert clean("  Well\tplayed \n Zoë! 🏏 ") == "Well played Zoë! 🏏"
    for text in ("👩‍👩‍👧 family", "क्या शॉट है", "ನಮಸ್ಕಾರ", "می‌خواهم"):  # joiners carry meaning here
        assert clean(text) == text
    assert clean("ad\u202emin\u202c\ufeff") == "admin" and clean("\x00\u200b\x07") == ""


# ---- too much ------------------------------------------------------------------------
def test_large_requests_are_refused_before_they_are_read(server):
    big = json.dumps({"question": "a" * 3_000_000})
    r = httpx.post(
        server.url + "/api/matches/demo/ask", content=big, headers={"Content-Type": "application/json"}, **PATIENT
    )
    assert r.status_code == 413 and "error" in r.json()

    def drip():
        for _ in range(200):
            yield b"a" * 1000

    assert (
        httpx.post(
            server.url + "/api/matches/demo/ask",
            content=drip(),
            headers={"Content-Type": "application/json"},
            **PATIENT,
        ).status_code
        == 413
    ), "no length given"
    assert httpx.get(server.url + "/api/health").status_code == 200


# ---- answers ---------------------------------------------------------------------------
def test_every_error_has_the_documented_shape(server):
    admin = httpx.post(
        server.url + "/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, **PATIENT
    ).json()["token"]
    c = httpx.Client(base_url=server.url, headers={"Authorization": f"Bearer {admin}"}, **PATIENT)
    for status, r in [
        (404, c.get("/api/nope")),
        (404, c.get("/api")),
        (404, c.get("/api/matches/nope")),
        (405, c.put("/api/matches/demo/chat", json={})),
        (422, c.post("/api/auth/login", content=b"{oops")),
        (422, c.get("/api/matches/demo/balls?since=x")),
        (404, c.delete("/api/matches/demo/chat/999999")),
        (422, c.delete("/api/matches/demo/chat/99999999999999999999")),
        (422, c.post("/api/matches/demo/simulate", json={"action": "fly"})),
    ]:
        assert r.status_code == status and isinstance(r.json().get("error"), str), (
            r.request.url,
            r.status_code,
            r.text,
        )


def test_a_crash_is_answered_politely_and_the_connection_survives(monkeypatch):
    import asyncio

    from app.edge import Edge

    async def broken(scope, receive, send):
        raise RuntimeError("secret detail")

    async def go():
        sent = []

        async def send(m):
            sent.append(m)

        await Edge(broken, lambda _: [])(
            {"type": "http", "method": "GET", "path": "/api/x", "headers": [], "scheme": "http"}, None, send
        )
        return sent

    start, body = asyncio.run(go())
    assert start["status"] == 500 and "error" in json.loads(body["body"]) and b"secret" not in body["body"]


def test_safety_headers(server):
    page = httpx.get(server.url + "/", headers={"X-Forwarded-Proto": "https"}, **PATIENT)
    api = httpx.get(server.url + "/api/health", **PATIENT)
    for r in (page, api):
        assert (
            r.headers["x-content-type-options"] == "nosniff" and "microphone=(self)" in r.headers["permissions-policy"]
        )
    assert "max-age" in page.headers["strict-transport-security"] and "strict-transport-security" not in api.headers, (
        "only over https"
    )
    assert (
        "frame-ancestors 'none'" in page.headers["content-security-policy"]
        and "'unsafe-inline'" not in page.headers["content-security-policy"].split("script-src")[1]
    )
    assert api.headers["cache-control"] == "no-store"


def test_forged_tokens(server):
    f, part = Fan(server.url), lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    who = {"sub": f.user["id"], "exp": int(time.time()) + 999}
    for token in (
        part({"alg": "none"}) + "." + part(who) + ".",
        f.token.rsplit(".", 1)[0] + ".",
        part({"alg": "HS256"}) + "." + part(who) + ".AAAA",
    ):
        assert (
            httpx.get(server.url + "/api/auth/me", headers={"Authorization": f"Bearer {token}"}, **PATIENT).status_code
            == 401
        )


@pytest.mark.parametrize(
    "given,used",
    [
        ("postgres://u:p%40ss@db.example:5432/app", "postgresql+asyncpg://u:p%40ss@db.example:5432/app"),
        (
            "postgresql://u:p@ep-1.neon.tech/neondb?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://u:p@ep-1.neon.tech/neondb?ssl=require",
        ),
        (
            "postgresql://u:p@db.example/app?sslmode=verify-full&application_name=x",
            "postgresql+asyncpg://u:p@db.example/app?ssl=verify-full&application_name=x",
        ),
        ("sqlite+aiosqlite:///a.db", "sqlite+aiosqlite:///a.db"),
    ],
)
def test_a_database_address_works_as_its_host_hands_it_out(given, used):
    """The free database on Render ends after 30 days. The next one may be somewhere else, and would not have let us start."""
    from app.config import Settings

    assert Settings(database_url=given, jwt_secret="x" * 40).database_url == used


def test_being_looked_after_does_not_fill_the_log(tmp_path):
    s = Server(tmp_path / "log.db", LOG_LEVEL="info")
    try:
        for method in ("GET", "HEAD") * 5:
            r = httpx.request(method, s.url + "/api/health")
            assert r.status_code == 200 and r.headers["x-app"] == "cricpulse"
        assert httpx.get(s.url + "/api/health").json() == {"status": "ok"}, "exactly what the contract says"
        httpx.get(s.url + "/api/matches")
        httpx.get(s.url + "/api/matches/demo/chat?room=SECRET", headers={"X-Forwarded-For": "203.0.113.7"})

        async def visit():
            async with websockets.connect(s.url.replace("http", "ws") + "/ws?matchId=demo") as ws:
                await ws.recv()

        asyncio.run(visit())
        time.sleep(0.3)
        s.log.seek(0)
        said = s.log.read()
        assert "GET /api/matches" in said and "/api/health" not in said
        requests = [
            line for line in said.splitlines() if "HTTP/1.1" in line or "WebSocket" in line or "connection" in line
        ]
        assert requests and not re.search(
            r"127\.0\.0\.1|203\.0\.113|SECRET|WebSocket|connection open", "\n".join(requests)
        ), "the privacy page says that addresses are not kept"
    finally:
        s.stop()


# ---- found by planting mistakes: nothing noticed when these were gone ------------------------
def test_a_sign_in_lasts_for_seven_days():
    import jwt

    from app import security
    from app.db import User

    seen = jwt.decode(security.make_token(User(id="x", sign_in=1)), options={"verify_signature": False})
    assert seen["exp"] - seen["iat"] == 7 * 86_400


def test_whoever_makes_accounts_or_guesses_is_counted(monkeypatch):
    """Without the count, a script could fill the database with guests."""
    from app import limits
    from app.main import app

    counted = []

    async def hit(key, limit, window):
        counted.append(key.split(":")[0])
        return 5.0, ("", 0.0)  # always too many

    monkeypatch.setattr(limits, "_hit", hit)
    who = {
        "email": "a@example.com",
        "password": "password123",
        "name": "Ann",
        "code": "x",
        "newPassword": "password123",
    }

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as fan:
            return [await fan.post(f"/api/auth/{path}", json=who) for path in ("signup", "guest", "login", "recover")]

    answers = asyncio.run(go())
    assert [(r.status_code, r.headers["retry-after"]) for r in answers] == [(429, "5")] * 4
    assert counted == ["signup", "signup", "login", "login"]


@pytest.mark.parametrize("length,status", [("10", 200), ("-1", 413), ("ten", 413), ("40000", 413)])
def test_a_request_with_an_odd_length_is_turned_away(length, status):
    from app.edge import Edge

    said = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(m):
        said.append(m)

    scope = {
        "type": "http",
        "method": "POST",
        "scheme": "http",
        "path": "/api/x",
        "headers": [(b"content-length", length.encode())],
    }
    asyncio.run(Edge(app, lambda _: [])(scope, None, send))
    assert said[0]["status"] == status


def test_one_address_cannot_take_every_connection(tmp_path):
    """A script could otherwise fill the server until nobody else gets in."""
    s = Server(tmp_path / "many.db", SOCKETS_PER_ADDRESS="3", TRUST_PROXY="true")
    url = s.url.replace("http", "ws") + "/ws?matchId=demo"

    async def first(ws):
        try:
            return json.loads(await asyncio.wait_for(ws.recv(), 5))["type"]
        except websockets.ConnectionClosed as e:
            return e.rcvd.code

    async def go():
        connect = lambda who="203.0.113.7": websockets.connect(url, additional_headers={"X-Forwarded-For": who})
        inside = [await connect() for _ in range(3)]
        said = [await first(ws) for ws in inside]
        async with connect() as one_more, connect("203.0.113.8") as somebody_else:
            said += [await first(one_more), await first(somebody_else)]
        await inside[0].close()
        await asyncio.sleep(0.2)
        async with connect() as later:
            said.append(await first(later))
        for ws in inside:
            await ws.close()
        return said

    try:
        assert asyncio.run(go()) == ["hello"] * 3 + [1013, "hello", "hello"]
    finally:
        s.stop()
