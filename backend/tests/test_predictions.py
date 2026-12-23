"""Prediction rules, driven ball by ball: the admin pauses the match and bowls each delivery."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import Fan

BALL_SPEED = "1"
M = "/api/matches/demo"


class Match:
    def __init__(self, admin):
        self.admin = admin
        self.do(action="pause")
        time.sleep(0.6)

    def do(self, **body):
        assert self.admin.post(M + "/simulate", json=body).status_code == 200

    def state(self):
        return self.admin.get(M).json()["match"]

    def bowl(self, outcome):
        before = self.state()["lastSeq"]
        self.do(action="ball", outcome=outcome)
        for _ in range(100):
            if (s := self.state())["lastSeq"] > before:
                assert s["lastSeq"] == before + 1, "the match should be paused"
                return s
            time.sleep(0.02)
        raise AssertionError("no ball was bowled")

    def finish_over(self, outcome="0"):
        s = self.state()
        while s["score"]["balls"] % 6 or s["score"]["balls"] == 0:
            s = self.bowl(outcome)
        return s


@pytest.fixture
def match(admin):
    return Match(admin)


def predict(f, over, bucket, innings=1):
    return f.http.post(M + "/predictions", json={"innings": innings, "over": over, "bucket": bucket})


def test_lock_one_each_scoring_and_leaderboard(server, match):
    s = match.finish_over()
    now, nxt = s["score"]["balls"] // 6, s["openPrediction"]["over"]
    assert nxt == now + 1
    right, near, far, late = (Fan(server.url, n) for n in ("Right", "Near", "Far", "Late"))

    assert predict(right, now, "0-5").status_code == 409, "an over already bowled"
    assert predict(right, nxt + 1, "0-5").status_code == 409, "not open yet"
    assert predict(right, nxt, "0-4").status_code == 422
    assert predict(right, nxt, "0-5").status_code == 201
    assert predict(right, nxt, "11+").status_code == 409, "one per over"
    assert predict(near, nxt, "6-10").status_code == 201
    assert predict(far, nxt, "11+").status_code == 201

    match.bowl("1")
    assert predict(late, nxt, "0-5").status_code == 409, "locked by the first ball"
    assert match.state()["openPrediction"]["over"] == nxt + 1
    assert right.http.get(M + "/predictions/me").json()["predictions"][0]["status"] == "open"
    match.finish_over("0")

    board = {r["name"]: r for r in match.admin.get(M + "/leaderboard").json()["leaderboard"]}
    assert (board["Right"]["points"], board["Near"]["points"], board["Far"]["points"]) == (10, 3, 0)
    assert board["Right"]["rank"] == 1 and board["Right"]["streak"] == 1 and board["Right"]["accuracy"] == 100
    assert "Late" not in board
    p = near.http.get(M + "/predictions/me").json()["predictions"][0]
    assert (p["status"], p["points"], p["runs"]) == ("settled", 3, 1)


def test_twenty_simultaneous_taps_make_one_prediction(server, match):
    match.finish_over()
    over, f = match.state()["openPrediction"]["over"], Fan(server.url)
    with ThreadPoolExecutor(20) as pool:
        codes = sorted(pool.map(lambda i: predict(f, over, ["0-5", "6-10", "11+"][i % 3]).status_code, range(20)))
    assert codes == [201] + [409] * 19


def test_no_prediction_lands_after_the_ball_that_locks_it(server, match):
    """Fire predictions while the over starts. Every accepted one must predate the first ball."""
    match.finish_over()
    over, fans = match.state()["openPrediction"]["over"], [Fan(server.url) for _ in range(12)]
    go, results = threading.Event(), []

    def tap(f, delay):
        go.wait()
        time.sleep(delay)
        results.append(predict(f, over, "0-5").status_code)

    threads = [threading.Thread(target=tap, args=(f, i * 0.004)) for i, f in enumerate(fans)]
    for t in threads:
        t.start()
    go.set()
    match.bowl("0")
    for t in threads:
        t.join()
    assert set(results) <= {201, 409}
    assert predict(Fan(server.url), over, "0-5").status_code == 409


def test_unbowled_over_is_void_and_restart_opens_a_new_match(server, match):
    match.finish_over()
    s, f = match.state(), Fan(server.url)
    assert predict(f, s["openPrediction"]["over"], "0-5").status_code == 201
    match.do(action="restart")
    time.sleep(1)
    p = f.http.get(M + "/predictions/me").json()["predictions"][0]
    assert (p["status"], p["points"]) == ("void", 0)
    after = match.state()
    assert after["round"] == s["round"] + 1 and after["lastSeq"] > s["lastSeq"], "seq keeps rising across matches"


def test_ball_calls_score_apart_from_overs(server, match):
    f = Fan(server.url)
    assert f.http.post(M + "/ball-calls", json={"outcome": "boundary"}).status_code == 201
    assert f.http.post(M + "/ball-calls", json={"outcome": "dot"}).status_code == 409
    match.bowl("4")
    me = f.http.get(M + "/predictions/me").json()
    assert me["callStanding"]["points"] == 35 and me["standing"] is None
    assert f.http.post(M + "/ball-calls", json={"outcome": "wicket"}).status_code == 201
    match.bowl("0")
    row = f.http.get(M + "/predictions/me").json()["callStanding"]
    assert [row[k] for k in ("points", "played", "correct", "accuracy", "streak")] == [35, 2, 1, 50, 0]


def test_a_room_has_a_board_of_its_own(server, match):
    """Ann and Ben share a room, Cat is in another one."""
    ann, ben, cat = (Fan(server.url, n) for n in ("Ann", "Ben", "Cat"))
    code = ann.http.post("/api/rooms", json={"name": "Two of us"}).json()["room"]["code"]
    assert ben.http.post("/api/rooms/join", json={"code": code}).status_code == 200
    assert cat.http.post("/api/rooms", json={"name": "Elsewhere"}).status_code == 201
    match.finish_over()
    for picks in (("6-10", "0-5", "0-5"), ("0-5", "11+", "0-5")):  # and no over brings a run
        over = match.state()["openPrediction"]["over"]
        assert [predict(f, over, pick).status_code for f, pick in zip((ann, ben, cat), picks, strict=True)] == [201] * 3
        match.bowl("0")
        match.finish_over("0")

    def board(fan, query=""):
        return fan.http.get(M + "/leaderboard" + query).json()

    def told(rows):
        return {r["name"]: [r[k] for k in ("points", "played", "correct", "accuracy", "streak")] for r in rows}

    room = board(ann, f"?room={code}")["leaderboard"]
    assert told(room) == {"Ann": [13, 2, 1, 50, 1], "Ben": [10, 2, 1, 50, 0]} and [r["rank"] for r in room] == [1, 2]
    everyone = board(cat)["leaderboard"]
    assert told(everyone)["Cat"] == [20, 2, 2, 100, 2] and {"Ann", "Ben"} < told(everyone).keys()
    cut = board(ben, f"?room={code}&limit=1")
    assert told(cut["leaderboard"]).keys() == {"Ann"} and cut["me"]["rank"] == 2, (
        "the place in the room, not in the world"
    )

    assert {"Ann", "Ben", "Cat"} <= told(board(ann, "?scope=round")["leaderboard"]).keys()
    match.do(action="restart")
    time.sleep(1)
    assert board(ann, "?scope=round")["leaderboard"] == [] and "Ann" in told(board(ann)["leaderboard"])


def test_a_fan_is_compared_with_the_model_on_the_overs_both_played(server, match):
    early, late = Fan(server.url, "Early"), Fan(server.url, "Late riser")
    assert early.http.get(M + "/predictions/me").json()["versus"] is None
    match.finish_over()
    match.bowl("0")
    over = match.state()["openPrediction"]["over"]
    first = predict(early, over, "0-5").json()["prediction"]
    assert first["model"] in ("0-5", "6-10", "11+") and first["modelPoints"] == 0
    for _ in range(4):
        match.bowl("0")
    assert predict(late, over, "11+").json()["prediction"]["model"] == first["model"], "the model does not get to wait"
    match.bowl("0")
    before = match.admin.get(M + "/leaderboard").json()["model"]
    for outcome in ("6", "6", "0", "0", "0", "0"):
        match.bowl(outcome)
    worth = {"0-5": 0, "6-10": 3, "11+": 10}
    for f, mine in ((early, 0), (late, 10)):
        r = f.http.get(M + "/predictions/me").json()
        assert (r["predictions"][0]["points"], r["predictions"][0]["modelPoints"]) == (mine, worth[first["model"]])
        assert r["versus"] == {"overs": 1, "you": mine, "model": worth[first["model"]]}
    after = match.admin.get(M + "/leaderboard").json()["model"]
    assert after["played"] == before["played"] + 1 and after["points"] == before["points"] + worth[first["model"]]
    assert "The model" not in {r["name"] for r in match.admin.get(M + "/leaderboard").json()["leaderboard"]}, (
        "the table is for people"
    )
