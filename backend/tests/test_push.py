"""A wicket alert, encrypted and signed, delivered to a stand-in push service and decrypted as a browser would."""

import asyncio
import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import http_ece
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.db import PushSub, engine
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
