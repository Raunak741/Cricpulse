"""Wicket alerts: who gets one, when they end, and one delivered to a stand-in push service and decrypted as a browser would."""

import asyncio
import base64
import json
import os
import random
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import select

from app.cricket.engine import MatchState
from app.cricket.simulator import next_delivery
from app.cricket.squads import FIXTURES
from app.db import Match, PushSub, Session, WriteSession, engine
from app.migrations import migrate
from app.services import push


def test_alert_reaches_the_browser_and_can_be_read():
    got = {}

    class Service(BaseHTTPRequestHandler):
        def do_POST(self):
            got["auth"], got["body"] = (
                self.headers["authorization"],
                self.rfile.read(int(self.headers["content-length"])),
            )
            self.send_response(201)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.handle_request, daemon=True).start()

    async def go():
        await migrate()
        await push.setup()
        first = push.public_key
        await push.setup()
        assert push.public_key == first, "the key is kept, or every subscription would break on restart"
        await engine.dispose()

    asyncio.run(go())

    browser, secret = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    sub = PushSub(
        endpoint=f"http://127.0.0.1:{server.server_port}/x",
        match_id="demo",
        round=1,
        auth=b64(secret),
        p256dh=b64(browser.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)),
    )
    assert push._deliver(sub, json.dumps({"title": "Wicket!"})) == 201
    assert got["auth"].startswith("vapid ") and push.public_key in got["auth"]
    assert json.loads(http_ece.decrypt(got["body"], private_key=browser, auth_secret=secret, version="aes128gcm")) == {
        "title": "Wicket!"
    }


@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://updates.push.services.mozilla.com/wpush/v2/abc", True),
        ("https://web.push.apple.com/abc", True),
        ("https://sg2p.notify.windows.com/w/?token=abc", True),
        ("http://fcm.googleapis.com/fcm/send/abc", False),
        ("https://fcm.googleapis.com:8443/abc", False),
        ("https://evil-fcm.googleapis.com/abc", False),
        ("https://fcm.googleapis.com.evil.example/abc", False),
        ("https://fcm.googleapis.com@evil.example/abc", False),
        ("https://127.0.0.1/abc", False),
        ("https://[broken/abc", False),
        ("https://fcm.googleapis.com:port/abc", False),
    ],
)
def test_only_a_real_push_service_is_ever_called(url, ok):
    """The address comes from outside. Our server must not be talked into calling something else."""
    assert push.allowed_endpoint(url) is ok


def test_alerts_go_to_the_fans_of_this_match_and_end_with_it(monkeypatch):
    sent, runner = [], type("R", (), {"id": "demo"})()

    def deliver(sub, body):
        sent.append((sub.endpoint, json.loads(body)))
        return 410 if sub.endpoint == "uninstalled" else 201

    async def left():
        async with Session() as s:
            return set((await s.execute(select(PushSub.endpoint))).scalars())

    async def go():
        await migrate()
        async with WriteSession() as s:
            s.add_all([Match(id="demo"), Match(id="demo-2")])
            await s.flush()
            for name, match, number in (
                ("fan", "demo", 1),
                ("uninstalled", "demo", 1),
                ("next match", "demo", 2),
                ("other match", "demo-2", 1),
            ):
                s.add(PushSub(endpoint=name, match_id=match, round=number, p256dh="x", auth="y"))
            await s.commit()
        st, rng, wickets, after_first = MatchState(FIXTURES[0]), random.Random(5), [], None
        while not st.finished:
            st, b = st.play(next_delivery(st, rng), at=0)
            await push.on_ball(runner, b)
            wickets += [b] if b["isWicket"] else []
            if len(wickets) == 1 and after_first is None:
                after_first = await left()
        at_the_end = await left()
        await push.on_ball(runner, wickets[-1])
        await engine.dispose()
        return wickets, after_first, at_the_end

    monkeypatch.setattr(push, "_deliver", deliver)
    wickets, after_first, at_the_end = asyncio.run(go())
    assert [name for name, _ in sent] == ["fan", "uninstalled"] + ["fan"] * (len(wickets) - 1), "one for each wicket"
    assert after_first == {"fan", "next match", "other match"}, "a browser that is gone is forgotten"
    assert at_the_end == {"next match", "other match"}, "alerts are for one match"
    first, w = sent[0][1], wickets[0]["wicket"]
    assert first["title"] == f"Wicket! {w['player']} {w['runs']} ({w['balls']})" and first["url"] == "/?match=demo"
