"""Guests join with one tap. The public leaderboard is for those who are playing."""

import time

import httpx
from conftest import Fan, Server

M = "/api/matches/demo"


def test_an_idle_guest_leaves_the_public_table_and_is_back_after_the_next_go(tmp_path):
    s = Server(tmp_path / "g.db", BALL_SPEED="8", GUESTS_FOR="7")

    def table(http=httpx, **q):
        return [
            r["name"]
            for r in http.get((s.url if http is httpx else "") + M + "/leaderboard", params=q).json()["leaderboard"]
        ]

    def play(*players):
        """Each predicts the next over. Returns when it is settled."""
        for _ in range(200):
            o = httpx.get(s.url + M).json()["match"]["openPrediction"]
            if all(
                p.post(
                    M + "/predictions", json={"innings": o["innings"], "over": o["over"], "bucket": "6-10"}
                ).status_code
                == 201
                for p in players
            ):
                break
            time.sleep(0.1)
        until(lambda: players[0].get(M + "/predictions/me").json()["predictions"][0]["status"] != "open")

    def until(true, seconds=12):
        end = time.time() + seconds
        while not true():
            assert time.time() < end
            time.sleep(0.1)

    try:
        regular, test = Fan(s.url, "Regular", at="fans.example.org").http, Fan(s.url).http
        token = httpx.post(s.url + "/api/auth/guest", json={"name": "Passing by"}).json()["token"]
        guest = httpx.Client(base_url=s.url, headers={"Authorization": f"Bearer {token}"}, timeout=20)
        room = guest.post("/api/rooms", json={"name": "Friends", "matchId": "demo"}).json()["room"]["code"]
        play(guest, regular, test)
        assert set(table()) == {"Passing by", "Regular", "Test fan"}
        until(lambda: table() == ["Regular"])
        assert guest.get(M + "/leaderboard").json()["me"]["name"] == "Passing by", "the points are not lost"
        assert test.get(M + "/leaderboard").json()["me"]["name"] == "Test fan", "an account of a test is like a guest"
        assert table(guest, room=room) == ["Passing by"], "friends still see each other"
        play(guest)
        assert set(table()) == {"Passing by", "Regular"}
        assert httpx.get(s.url + M + "/leaderboard", params={"game": "balls"}).json()["leaderboard"] == []
    finally:
        s.stop()
