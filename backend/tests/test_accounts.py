"""Looking after an account, and leaving. And databases that are older than the code."""
import asyncio
import json
import sqlite3
import time

import asyncpg
import httpx
import pytest
import websockets
from conftest import Fan, Server, database_url
from sqlalchemy import func, inspect, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app import db, migrations
from app.db import BallCall, Base, ChatMessage, Match, Prediction, Room, RoomMember, User
from app.security import _hasher
from app.services import accounts

M = "/api/matches/demo"


def signed(url, token):
    return httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=20)


def predict(http):
    """One prediction for an over that is still open. Overs start all the time, so it may take a few tries."""
    for _ in range(40):
        o = http.get(M).json()["match"]["openPrediction"]
        if (r := http.post(M + "/predictions", json={"innings": o["innings"], "over": o["over"], "bucket": "6-10"})).status_code == 201:
            return r.json()
        time.sleep(0.1)
    raise AssertionError("no over to predict")


# ---- through the front door ----------------------------------------------------------
def test_a_guest_who_signs_up_keeps_everything(server):
    token = httpx.post(server.url + "/api/auth/guest", json={"name": "Passing by"}).json()["token"]
    guest = signed(server.url, token)
    predict(guest)
    room = guest.post("/api/rooms", json={"name": "Friends"}).json()["room"]["code"]
    before = guest.get("/api/auth/me").json()["user"]
    email = f"{before['id'][:10]}@example.com"
    r = guest.post("/api/auth/signup", json={"email": email, "password": "password123", "name": "Here to stay"})
    assert r.status_code == 201 and r.json()["user"] == {**before, "email": email, "name": "Here to stay", "guest": False}
    again = signed(server.url, httpx.post(server.url + "/api/auth/login", json={"email": email, "password": "password123"}).json()["token"])
    assert len(again.get(M + "/predictions/me").json()["predictions"]) == 1 and [x["code"] for x in again.get("/api/rooms").json()["rooms"]] == [room]
    # Somebody with an account who signs up once more gets a second account, and the first stays as it was.
    other = again.post("/api/auth/signup", json={"email": "2" + email, "password": "password123", "name": "Another"}).json()["user"]
    assert other["id"] != before["id"] and again.get("/api/auth/me").json()["user"]["email"] == email


def test_a_new_password_ends_every_other_sign_in(server, fan):
    elsewhere = signed(server.url, httpx.post(server.url + "/api/auth/login", json={"email": fan.email, "password": fan.password}).json()["token"])
    assert fan.http.post("/api/auth/password", json={"password": "wrong-one", "newPassword": "something-else"}).status_code == 403
    assert fan.http.post("/api/auth/password", json={"password": fan.password, "newPassword": "short"}).status_code == 422
    assert elsewhere.get("/api/auth/me").status_code == 200
    r = fan.http.post("/api/auth/password", json={"password": fan.password, "newPassword": "something-else"})
    assert r.status_code == 200 and signed(server.url, r.json()["token"]).get("/api/auth/me").status_code == 200
    assert elsewhere.get("/api/auth/me").status_code == 401 and fan.http.get("/api/auth/me").status_code == 401
    assert [httpx.post(server.url + "/api/auth/login", json={"email": fan.email, "password": p}).status_code for p in (fan.password, "something-else")] == [401, 200]


def test_sign_out_everywhere_leaves_this_device_signed_in(server, fan):
    lost = signed(server.url, httpx.post(server.url + "/api/auth/login", json={"email": fan.email, "password": fan.password}).json()["token"])
    here = signed(server.url, fan.http.post("/api/auth/sign-out-everywhere").json()["token"])
    assert (lost.get("/api/auth/me").status_code, fan.http.get("/api/auth/me").status_code, here.get("/api/auth/me").status_code) == (401, 401, 200)


def test_a_recovery_code_opens_the_door_once(server, fan):
    recover = lambda code, password="brand-new-1": httpx.post(server.url + "/api/auth/recover", json={"email": fan.email, "code": code, "newPassword": password})
    assert recover("AAAA-BBBB-CCCC-DDDD").status_code == 401, "nobody has made a code yet"
    assert fan.http.post("/api/auth/recovery-code", json={"password": "wrong-one"}).status_code == 403, "a phone left on a table is not enough"
    code = fan.http.post("/api/auth/recovery-code", json={"password": fan.password}).json()["code"]
    assert recover("AAAA-BBBB-CCCC-DDDD").status_code == 401
    r = recover(code.lower().replace("-", " "))  # typed by hand
    assert r.status_code == 200 and signed(server.url, r.json()["token"]).get("/api/auth/me").json()["user"]["email"] == fan.email
    assert fan.http.get("/api/auth/me").status_code == 401 and recover(code).status_code == 401, "used up, and the old sign-ins are over"
    assert httpx.post(server.url + "/api/auth/recover", json={"email": "nobody@example.com", "code": code, "newPassword": "brand-new-1"}).status_code == 401


def test_guessing_a_recovery_code_or_a_password_here_is_limited_like_a_login(server, fan):
    tries = [httpx.post(server.url + "/api/auth/recover", json={"email": fan.email, "code": f"{n:016}", "newPassword": "brand-new-1"}).status_code for n in range(6)]
    tries += [fan.http.post("/api/auth/password", json={"password": f"guess-{n}", "newPassword": "something-else"}).status_code for n in range(6)]
    assert tries == [401] * 6 + [403] * 4 + [429] * 2


def test_deleting_an_account_leaves_nothing_behind(server, fan):
    friend = Fan(server.url, "Friend")
    predict(fan.http)
    room = fan.http.post("/api/rooms", json={"name": "Ours"}).json()["room"]["code"]
    alone = fan.http.post("/api/rooms", json={"name": "Mine"}).json()["room"]["code"]
    friend.http.post("/api/rooms/join", json={"code": room})
    said = [fan.http.post(M + "/chat", json={"text": text, **({"room": code} if code else {})}).json()["message"]["id"] for text, code in (("What a match", None), ("Only for us", room), ("Note to self", alone))]

    async def leave():
        async with websockets.connect(server.url.replace("http", "ws") + "/ws?matchId=demo") as ws:
            await ws.send(json.dumps({"type": "auth", "token": friend.token}))
            await ws.send(json.dumps({"type": "ping", "t": 1}))
            while json.loads(await ws.recv())["type"] != "pong":
                pass
            assert fan.http.post("/api/auth/delete-account", json={"password": "wrong-one"}).status_code == 403
            assert fan.http.post("/api/auth/delete-account", json={"password": fan.password}).status_code == 200
            removed = set()
            while len(removed) < 2:
                m = json.loads(await asyncio.wait_for(ws.recv(), 10))
                removed |= {m["id"]} if m["type"] == "chat_removed" else set()
            return removed
    assert asyncio.run(leave()) == set(said[:2]), "gone from open screens too, and the friend never hears of the room that was not shared"
    assert fan.http.get("/api/auth/me").status_code == 401 and httpx.post(server.url + "/api/auth/login", json={"email": fan.email, "password": fan.password}).status_code == 401
    shown = friend.http.get(M + "/chat").json()["messages"] + friend.http.get(M + "/chat", params={"room": room}).json()["messages"]
    assert not {m["id"] for m in shown} & set(said) and friend.http.get("/api/rooms").json()["rooms"][0]["members"] == 1, "the room goes on for the others"
    assert friend.http.post("/api/rooms/join", json={"code": alone}).status_code == 404
    assert not [r for r in friend.http.get(M + "/leaderboard").json()["leaderboard"] if r["userId"] == fan.user["id"]]
    assert Fan.__init__(again := object.__new__(Fan), server.url) is None and again.user["id"] != fan.user["id"]


def test_a_guest_leaves_without_a_password_and_the_admin_not_at_all(server, admin):
    guest = signed(server.url, httpx.post(server.url + "/api/auth/guest", json={"name": "Passing by"}).json()["token"])
    assert guest.post("/api/auth/password", json={"password": "", "newPassword": "something-else"}).status_code == 409
    assert guest.post("/api/auth/delete-account", json={}).json() == {"ok": True} and guest.get("/api/auth/me").status_code == 401
    assert admin.post("/api/auth/delete-account", json={"password": "x"}).status_code == 409 and admin.post("/api/auth/password", json={"password": "x", "newPassword": "something-else"}).status_code == 409


def test_after_logging_out_a_page_hears_nothing_more_from_private_rooms(server, fan):
    room = fan.http.post("/api/rooms", json={"name": "Ours"}).json()["room"]["code"]

    async def go():
        async with websockets.connect(server.url.replace("http", "ws") + "/ws?matchId=demo") as ws:
            async def heard(token, text):
                await ws.send(json.dumps({"type": "auth", "token": token}))
                await ws.send(json.dumps({"type": "ping", "t": 1}))
                while json.loads(await ws.recv())["type"] != "pong":
                    pass
                assert fan.http.post(M + "/chat", json={"text": text, "room": room}).status_code == 201
                await ws.send(json.dumps({"type": "ping", "t": 2}))
                got = []
                while (m := json.loads(await ws.recv()))["type"] != "pong":
                    got += [m["message"]["text"]] if m["type"] == "chat" else []
                return got
            return [await heard(fan.token, "one"), await heard(None, "two"), await heard("not a token", "three"), await heard(fan.token, "four")]
    assert asyncio.run(go()) == [["one"], [], [], ["four"]]


# ---- behind the scenes ----------------------------------------------------------------
@pytest.fixture
def memory(monkeypatch):
    """An empty database in memory, and a way to run something in it."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    make = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(accounts, "WriteSession", make)
    monkeypatch.setattr(migrations, "engine", engine)

    def run(work):
        async def go():
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.create_all)
            return await work(make)
        return asyncio.run(go())
    return run


def test_what_nobody_sees_any_more_is_deleted(memory):
    now, day = db.now_ms(), 24 * accounts.HOUR

    async def work(make):
        async with make() as s:
            s.add(Match(id="demo"))
            for name, email, age in (("old guest", None, 9), ("new guest", None, 5), ("member", "m@example.com", 400)):
                s.add(User(id=name, name=name, email=email, created_at=now - age * day))
                s.add_all([Prediction(user_id=name, match_id="demo", round=1, innings=1, over=1, bucket="0-5"), BallCall(user_id=name, match_id="demo", seq=1, outcome="4")])
            s.add_all([Room(id="shared", code="AAAAAA", name="x", match_id="demo", owner_id="old guest"), Room(id="alone", code="BBBBBB", name="x", match_id="demo", owner_id="old guest"), Room(id="other", code="CCCCCC", name="x", match_id="demo", owner_id="member")])
            s.add_all(RoomMember(room_id=r, user_id=u) for r, u in (("shared", "old guest"), ("shared", "new guest"), ("shared", "member"), ("alone", "old guest"), ("other", "member"), ("other", "old guest")))
            for i, (room, user, hours) in enumerate(((None, "member", 5), (None, "member", 7), ("other", "member", 24 * 6), ("other", "member", 24 * 8), ("other", "old guest", 1), ("alone", "old guest", 1)), 1):
                s.add(ChatMessage(id=i, match_id="demo", room_id=room, user_id=user, name=user, text="hi", created_at=now - hours * accounts.HOUR))
            await s.commit()
        first, second = await accounts.tidy(), await accounts.tidy()
        async with make() as s:
            left = {t.__tablename__: (await s.execute(select(func.count()).select_from(t))).scalar_one() for t in (User, Prediction, BallCall, Room, RoomMember)}
            return first, second, left, sorted((await s.execute(select(ChatMessage.id))).scalars()), (await s.get(Room, "shared")).owner_id
    first, second, left, messages, owner = memory(work)
    assert first == (2, 1) and second == (0, 0)
    assert left == {"users": 2, "predictions": 2, "ball_calls": 2, "rooms": 2, "room_members": 3}
    assert messages == [1, 3] and owner in ("member", "new guest")


OLD_USERS = "CREATE TABLE users (id VARCHAR(32) NOT NULL PRIMARY KEY, email VARCHAR(254) UNIQUE, name VARCHAR(40) NOT NULL, password_hash VARCHAR(200), role VARCHAR(10) NOT NULL, created_at BIGINT NOT NULL)"


def test_an_older_database_is_brought_up_to_date_and_keeps_its_fans(tmp_path):
    """Exactly what happens at the first start of this version on the live database, on SQLite and on Postgres."""
    path, raju = tmp_path / "old.db", f"INSERT INTO users VALUES ('u1', 'raju@example.com', 'Raju', '{_hasher.hash('password123')}', 'fan', 1)"
    url = database_url(path)
    if url.startswith("sqlite"):
        c = sqlite3.connect(path)
        c.execute(OLD_USERS)
        c.execute(raju)
        c.commit()
        c.close()
    else:
        async def old():
            c = await asyncpg.connect(url)
            await c.execute(OLD_USERS)
            await c.execute(raju)
            await c.close()
        asyncio.run(old())
    for _ in range(2):  # the second start finds nothing to do
        s = Server(path)
        try:
            r = httpx.post(s.url + "/api/auth/login", json={"email": "raju@example.com", "password": "password123"})
            assert r.status_code == 200 and r.json()["user"]["name"] == "Raju"
            assert signed(s.url, r.json()["token"]).post("/api/auth/recovery-code", json={"password": "password123"}).status_code == 200
        finally:
            s.stop()


def test_the_steps_lead_to_the_same_table_as_the_models(memory, monkeypatch):
    """Otherwise a new database and an old one would slowly become two different things."""
    async def work(make):
        async with migrations.engine.begin() as c:
            built = await c.run_sync(lambda x: {(k["name"], str(k["type"]), k["nullable"]) for k in inspect(x).get_columns("users")})
            await c.execute(text("DROP TABLE users"))
            await c.execute(text(OLD_USERS))
        await migrations.migrate()
        async with migrations.engine.begin() as c:
            return built, await c.run_sync(lambda x: {(k["name"], str(k["type"]), k["nullable"]) for k in inspect(x).get_columns("users")})
    built, stepped = memory(work)
    assert built == stepped


def test_a_step_that_fails_leaves_the_database_as_it_was(memory, monkeypatch):
    async def work(make):
        async with migrations.engine.begin() as c:
            await c.execute(text("DROP TABLE users"))
            await c.execute(text(OLD_USERS))
        good = migrations.STEPS
        monkeypatch.setattr(migrations, "STEPS", (*good, "ALTER TABLE no_such_table ADD COLUMN x INTEGER"))
        with pytest.raises(Exception, match="no_such_table"):
            await migrations.migrate()
        monkeypatch.setattr(migrations, "STEPS", good)
        async with migrations.engine.begin() as c:
            return (await c.execute(text("SELECT count(*) FROM kv WHERE key = 'schema'"))).scalar()
    assert memory(work) == 0
