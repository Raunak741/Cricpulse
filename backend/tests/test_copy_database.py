"""A backup is worth something only if it can be put back."""

import subprocess
import sys
from pathlib import Path

import httpx
from conftest import Fan, Server, database_url

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "copy_database.py"
M = "/api/matches/demo"


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60)


def address(db):
    """As a person would type it: a file, or the address of a Postgres."""
    url = database_url(db)
    return str(db) if url.startswith("sqlite") else url


def test_a_backup_brings_everything_back_on_a_new_host(tmp_path):
    first = Server(tmp_path / "first.db", BALL_SPEED="20")
    fan = Fan(first.url, "Raju")
    room = fan.http.post("/api/rooms", json={"name": "Friends"}).json()["room"]["code"]
    assert fan.http.post(M + "/chat", json={"text": "keep this", "room": room}).status_code == 201
    first.stop()

    backup, new = tmp_path / "backup.db", tmp_path / "new.db"
    for source, target in ((address(tmp_path / "first.db"), str(backup)), (str(backup), address(new))):
        done = run(source, target)
        assert done.returncode == 0 and "counted again" in done.stdout, done.stdout + done.stderr
    assert run("--look", str(backup)).stdout.split("\n")[0].split()[1] in ("kv", "matches", "users")

    again = run(str(backup), address(new))
    assert again.returncode != 0 and "not empty" in again.stderr, "a second copy must not mix two databases"
    assert run(str(tmp_path / "typo.db"), str(tmp_path / "x.db")).returncode != 0 and not (tmp_path / "x.db").exists()

    second = Server(new, BALL_SPEED="20")
    try:
        # The same secret signs the tokens, so nobody even has to log in again.
        moved = httpx.Client(base_url=second.url, headers={"Authorization": f"Bearer {fan.token}"}, timeout=20)
        assert moved.get("/api/auth/me").json()["user"]["name"] == "Raju"
        assert [m["text"] for m in moved.get(M + "/chat", params={"room": room}).json()["messages"]] == ["keep this"]
        assert moved.post(M + "/chat", json={"text": "and go on", "room": room}).status_code == 201, "numbering goes on"
    finally:
        second.stop()
