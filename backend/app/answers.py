"""What the API answers, for its description at /api/docs.

These models are not run at every request: the balls are sent as they were stored, and checking them again would only cost
a small server time. Instead tests/test_contract.py compares a real answer of every endpoint with its model here, strictly:
a field that is missing, new or of another type fails the test. So this page cannot drift away from the server.
The web app has the same shapes in frontend/src/types/index.ts.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Bucket = Literal["0-5", "6-10", "11+"]
Outcome = Literal["dot", "runs", "boundary", "wicket"]


class Answer(BaseModel):
    # Built when somebody opens the page, not at every start: on a small server that would take a second.
    model_config = ConfigDict(extra="forbid", defer_build=True)


class Error(Answer):
    error: str = Field(examples=["That over is locked or not open yet. Open now: innings 1, over 8"])
    field: str | None = Field(None, description="Which part of the request is wrong, if it was one")


class Health(Answer):
    status: Literal["ok"]


class Ok(Answer):
    ok: Literal[True]


class Overruled(Answer):
    ball: str = Field(examples=["Boyd to Iyer, four, flicked through midwicket"])
    line: str = Field(description="What the AI wanted to say", examples=["Boyd gives him width, and Iyer cashes in."])
    why: str = Field(examples=["that ball was not on the off side: 'width'"])
    at: int


class Lines(Answer):
    shown: int
    refused: int = Field(
        description="By the checks. The AI then has to try again, and our own line stays until it does better"
    )
    overruled: list[Overruled] = Field(description="The last ones that were refused, newest first")


class Model(Answer):
    name: str
    good: int
    failed: int = Field(description="Too busy, out of its free allowance, too slow or garbled")
    seconds: float | None = Field(description="How long a good answer took on average")
    resting: bool = Field(description="It failed just now and is left alone for a while")


class Status(Answer):
    """What one server says about itself, since it started."""

    startedAt: int
    balls: int
    fans: int = Field(description="Watching now, on all servers")
    commentary: Lines
    models: list[Model]


# ---- accounts ----------------------------------------------------------------
class User(Answer):
    id: str
    email: str | None = Field(description="null for a guest")
    name: str
    role: Literal["fan", "admin"]
    guest: bool


class SignedIn(Answer):
    token: str = Field(description="Send it as `Authorization: Bearer <token>`. Good for 7 days")
    user: User


class Me(Answer):
    user: User


class RecoveryCode(Answer):
    code: str = Field(description="Shown once", examples=["K7QM-2XRA-9DPE-HW4T"])


# ---- the match ---------------------------------------------------------------
class Score(Answer):
    runs: int
    wickets: int
    balls: int
    overs: str = Field(examples=["7.4"])
    runRate: float
    target: int | None = Field(description="Runs to win. null in the first innings")
    need: int | None
    ballsLeft: int
    requiredRate: float | None


class Result(Answer):
    winner: str | None = Field(description="null for a tie")
    text: str = Field(examples=["India won by 6 wickets"])


class Wicket(Answer):
    kind: Literal["bowled", "caught", "lbw", "run out", "stumped", "hit wicket"]
    playerId: str
    player: str
    how: str = Field(examples=["c Boyd b Frost"])
    runs: int
    balls: int
    fielder: str | None


class Faced(Answer):
    runs: int
    balls: int


class Ends(Answer):
    strikerId: str | None
    nonStrikerId: str | None


class Ball(Answer):
    """One delivery with everything that follows from it. The same over HTTP and on the socket."""

    type: Literal["ball"]
    matchId: str
    seq: int = Field(description="Consecutive for ever, also from one match to the next")
    round: int = Field(description="Which match of the never-ending demo")
    innings: int
    over: int = Field(description="Counted from 1: ball 17.2 has over 18")
    ball: int
    label: str = Field(examples=["17.2"])
    battingTeam: str
    bowlingTeam: str
    batterId: str
    batter: str
    nonStrikerId: str
    nonStriker: str
    bowlerId: str
    bowler: str
    runs: int = Field(description="Off the bat and extras together")
    batRuns: int
    extras: int
    extraType: Literal["wide", "noball", "bye", "legbye"] | None
    isLegal: bool = Field(description="Counts as one of the six")
    isFour: bool
    isSix: bool
    freeHit: bool
    isWicket: bool
    wicket: Wicket | None
    symbol: str = Field(examples=["W", "4", "wd"])
    batterScore: Faced
    score: Score = Field(description="After this ball")
    overRuns: int
    overEnd: bool
    inningsEnd: bool
    matchEnd: bool
    next: Ends = Field(description="Who faces the next ball")
    result: Result | None
    at: int = Field(description="When it was bowled, in ms since 1970")
    text: str = Field(examples=["Frost to Rathore, four, driven through the covers"])
    win: dict[str, int] = Field(description="Win chance by team, in percent", examples=[{"IND": 62, "AUS": 38}])
    commentary: str
    commentarySource: Literal["ai", "rules"] = Field(
        description="`rules`: from the templates. The AI's line may replace it later"
    )


class Balls(Answer):
    balls: list[Ball]


class Team(Answer):
    code: str
    name: str


class TeamScore(Answer):
    battingTeam: str
    runs: int
    wickets: int
    balls: int


class TeamScoreOvers(TeamScore):
    overs: str


class MatchSummary(Answer):
    id: str
    status: Literal["live"]
    simulated: Literal[True]
    format: Literal["T20"]
    venue: str
    home: str
    away: str
    teams: dict[str, Team]
    round: int
    innings: int
    battingTeam: str
    bowlingTeam: str
    score: Score
    win: dict[str, int] | None
    result: Result | None
    scores: list[TeamScoreOvers]
    roundStartSeq: int = Field(description="The first ball of the match being played")
    lastSeq: int
    ballInterval: float = Field(description="Seconds between balls")
    viewers: int


class Matches(Answer):
    matches: list[MatchSummary]
    realScores: bool = Field(description="Whether /api/real-matches has anything")


class Toss(Answer):
    winner: str
    decision: Literal["bat", "bowl"]


class Player(Answer):
    id: str
    name: str
    role: str


class OpenOver(Answer):
    round: int
    innings: int
    over: int
    buckets: list[Bucket]


class PreviousMatch(Answer):
    round: int
    result: Result
    innings: list[TeamScore]


class InningsCard(Answer):
    round: int
    innings: int
    battingTeam: str
    headline: str
    score: str = Field(examples=["187/6 (20.0)"])
    highlights: list[str]
    source: Literal["ai", "rules"]


class Match(MatchSummary):
    toss: Toss
    squads: dict[str, list[Player]]
    openPrediction: OpenOver = Field(
        description="The only over that can be predicted now: the next one that has not started"
    )
    previous: PreviousMatch | None
    summaries: list[InningsCard]


class OneMatch(Answer):
    match: Match


class Results(Answer):
    results: list[PreviousMatch]


# ---- the scorecard -------------------------------------------------------------
class Extras(Answer):
    wide: int
    noball: int
    bye: int
    legbye: int
    total: int


class BattingLine(Answer):
    id: str
    name: str
    runs: int
    balls: int
    fours: int
    sixes: int
    strikeRate: float
    out: str | None = Field(description="null while not out")


class BowlingLine(Answer):
    id: str
    name: str
    balls: int
    overs: str
    maidens: int
    runs: int
    wickets: int
    economy: float
    dots: int
    wides: int
    noballs: int


class Fall(Answer):
    wicket: int
    runs: int
    over: str
    playerId: str
    player: str


class Partnership(Answer):
    batters: list[str]
    runs: int
    balls: int


class OverLine(Answer):
    over: int
    runs: int
    wickets: int
    balls: list[str]


class Innings(Answer):
    innings: int
    battingTeam: str
    bowlingTeam: str
    runs: int
    wickets: int
    balls: int
    overs: str
    runRate: float
    target: int | None
    extras: Extras
    batting: list[BattingLine]
    bowling: list[BowlingLine]
    fallOfWickets: list[Fall]
    partnerships: list[Partnership]
    overs_list: list[OverLine]


class TurningPoint(Answer):
    seq: int
    label: str
    innings: int
    team: str = Field(description="The side that gained")
    from_: int = Field(alias="from")
    to: int
    text: str


class Matchup(Answer):
    batterId: str
    batter: str
    bowlerId: str
    bowler: str
    balls: int
    runs: int
    dots: int
    boundaries: int
    wickets: int


class Scorecard(Answer):
    round: int
    seq: int
    toss: Toss
    result: Result | None
    innings: list[Innings]
    turningPoint: TurningPoint | None
    matchup: Matchup | None


# ---- predictions ---------------------------------------------------------------
class Prediction(Answer):
    id: int
    round: int
    innings: int
    over: int
    bucket: Bucket
    status: Literal["open", "settled", "void"] = Field(description="`void`: the over never happened")
    points: int = Field(description="10 for the right range, 3 for the one next to it")
    runs: int | None = Field(description="What the over went for")
    model: Bucket | None = Field(description="What the model picked for the same over")
    modelPoints: int


class Predicted(Answer):
    prediction: Prediction


class Standing(Answer):
    rank: int
    userId: str
    name: str
    points: int
    played: int
    correct: int
    accuracy: int = Field(description="Percent")
    streak: int


class Versus(Answer):
    """A fan against the model, on the overs that both predicted."""

    overs: int
    you: int
    model: int


class MyPredictions(Answer):
    predictions: list[Prediction]
    standing: Standing | None
    callStanding: Standing | None
    versus: Versus | None


class ModelRecord(Answer):
    """How the model has done in the match being played."""

    played: int
    correct: int
    points: int


class Leaderboard(Answer):
    leaderboard: list[Standing]
    me: Standing | None = Field(description="Your own row, also if it is too far down to be listed")
    model: ModelRecord


class BallCall(Answer):
    seq: int
    outcome: Outcome
    status: Literal["open", "settled"]


class Called(Answer):
    call: BallCall


# ---- chat, rooms, questions ------------------------------------------------------
class ChatMessage(Answer):
    id: int
    userId: str
    name: str
    text: str
    at: int
    room: str | None


class Sent(Answer):
    message: ChatMessage


class Messages(Answer):
    messages: list[ChatMessage]


class Room(Answer):
    code: str = Field(examples=["K7QM2X"])
    name: str
    matchId: str
    members: int


class OneRoom(Answer):
    room: Room


class Rooms(Answer):
    rooms: list[Room]


class AsOf(Answer):
    seq: int
    over: str | None


class Said(Answer):
    answer: str
    answered: bool = Field(description="false: the match data does not have it")
    facts: list[str] = Field(description="Ids of the facts that the answer is made of")
    source: Literal["ai", "rules"] = Field(description="Who chose the facts. The words are always the server's own")
    asOf: AsOf


# ---- the rest ----------------------------------------------------------------------
class PushKey(Answer):
    publicKey: str


class Subscribed(Answer):
    round: int = Field(description="Alerts stop when this match ends")


class Simulated(Answer):
    ok: Literal[True]
    action: Literal["ball", "speed", "pause", "resume", "restart"]
    lastSeq: int


class RealTeam(Answer):
    name: str
    code: str
    score: str | None
    overs: str | None


class RealMatch(Answer):
    id: str
    state: Literal["live", "upcoming", "finished"]
    startsAt: int
    format: str
    series: str | None
    note: str | None
    teams: list[RealTeam]


class Source(Answer):
    name: str
    url: str


class RealScores(Answer):
    on: bool
    matches: list[RealMatch]
    ageSeconds: int | None
    stale: bool
    source: Source


WHY = {
    401: "Nobody is signed in",
    403: "Not allowed",
    404: "No such thing",
    409: "Not now, or not again",
    422: "Something in the request is wrong",
    429: "Too many at once. `Retry-After` says when to come back",
}


def answers(model: type[Answer], *errors: int, status: int = 200) -> dict[str, Any]:
    """For a route's decorator: what it answers, and the ways in which it can refuse. Description only."""
    return {
        "status_code": status,
        "response_model": None,
        "responses": {status: {"model": model, "description": "Done"}}
        | {code: {"model": Error, "description": WHY[code]} for code in (*errors, 422)},
    }
