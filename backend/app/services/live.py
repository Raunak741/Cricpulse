"""Runs the matches: bowl, store, fan out. Everything slow happens afterwards."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, or_, select, update

from ..bus import SERVER_ID, bus
from ..config import settings
from ..cricket.engine import Ball, MatchState, bucket_for
from ..cricket.simulator import next_delivery
from ..cricket.squads import FIXTURES, Fixture
from ..db import BallRow, BallSession, InningsSummary, Match, Prediction, RoundResult, Session, WriteSession, now_ms
from ..door import door
from ..hub import hub
from . import predictions, presence
from .commentary_engine import engine

log = logging.getLogger("cricpulse.live")
AfterBall = Callable[["Runner", Ball], Awaitable[None]]
PAUSE_LIMIT = 60  # a paused match resumes by itself: the demo has to stay live
SLOW = 0.5  # seconds. A ball that takes longer than this gets a line in the log


class LostLease(Exception):
    """Another server is bowling this match."""


def dumps(x: Any) -> str:
    return json.dumps(x, separators=(",", ":"))


class Runner:
    def __init__(self, fixture: Fixture) -> None:
        self.fixture, self.id = fixture, fixture.id
        self.state = MatchState(fixture)
        self.log = hub.logs[fixture.id]
        self.round_starts: dict[int, int] = {}
        self.previous: dict[str, Any] | None = None
        self.summaries: list[dict[str, Any]] = []
        self.leader = False
        self.bowled = 0
        self.speed, self.paused_until = 1.0, 0.0
        self.rng = random.Random()
        self.commands: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.after_ball: list[AfterBall] = []
        self._busy = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    @property
    def interval(self) -> float:
        return self.fixture.interval / (self.speed * settings.ball_speed)

    @property
    def patience(self) -> float:
        """How long a ball may wait for a crowd that is still loading the match: it would arrive behind all the old ones.
        A ball at least every 3 seconds is promised, and they come every 2.5."""
        return 0.18 * self.interval

    @property
    def lease_seconds(self) -> float:
        return self.fixture.interval * 2 + 1

    # ---- state from storage --------------------------------------------
    async def load(self) -> None:
        async with WriteSession() as s:
            m = await s.get(Match, self.id)
            if not m:
                s.add(Match(id=self.id))
                await s.commit()
            else:
                self.speed = m.speed
        async with Session() as s:
            prev = (
                await s.execute(
                    select(RoundResult)
                    .where(RoundResult.match_id == self.id)
                    .order_by(RoundResult.round.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            self.previous = json.loads(prev.payload) if prev else None
        await self.catch_up()
        async with Session() as s:
            rows = (
                await s.execute(
                    select(InningsSummary)
                    .where(InningsSummary.match_id == self.id)
                    .order_by(InningsSummary.round.desc(), InningsSummary.innings.desc())
                    .limit(4)
                )
            ).scalars()
            self.summaries = [json.loads(r.payload) for r in rows]

    async def _stored(self, *where: Any) -> list[Ball]:
        async with Session() as s:
            rows = (
                await s.execute(
                    select(BallRow.payload, BallRow.commentary, BallRow.commentary_source)
                    .where(BallRow.match_id == self.id, *where)
                    .order_by(BallRow.seq)
                )
            ).all()
        balls = [json.loads(r.payload) for r in rows]
        for b, r in zip(balls, rows, strict=True):
            b["commentary"], b["commentarySource"] = (
                (r.commentary, r.commentary_source) if r.commentary else (engine.generate(b).text, "rules")
            )
        return balls

    async def catch_up(self) -> None:
        """Read every stored ball we do not have yet. When starting, only the matches kept in memory."""
        async with self._busy:
            where = [BallRow.seq > self.log.last]
            if not self.log.items:
                async with Session() as s:
                    newest = (
                        await s.execute(select(func.max(BallRow.round)).where(BallRow.match_id == self.id))
                    ).scalar() or 0
                where.append(BallRow.round > newest - settings.replay_rounds)
            balls = await self._stored(*where)
            for i, ball in enumerate(balls):
                self._take(ball)
                if i % 100 == 99:
                    await asyncio.sleep(0)
        if balls:
            hub.ball_added(self.id)

    def start_of(self, since: int) -> int:
        """Where a client begins. 0 means "I have nothing": the match being played, from its first ball."""
        return since or self.round_starts.get(self.state.round, self.log.last + 1) - 1

    async def older(self, since: int) -> tuple[int, list[str]]:
        """Balls after `since` that have left memory, and the seq of the last one. For a fan who was away a long time."""
        first = self.log.first
        if not 0 < since < first - 1:
            return since, []
        balls = await self._stored(BallRow.seq > since, BallRow.seq < first)
        return (balls[-1]["seq"] if balls else since), [dumps(b) for b in balls]

    def _take(self, ball: Ball, state: MatchState | None = None) -> None:
        """Make `ball` part of this server's view. `state` is given when we bowled it ourselves."""
        if state is None:
            state = self.state if self.state.round == ball["round"] else MatchState(self.fixture, ball["round"])
            state.last_seq = ball["seq"] - 1
            state.replay(ball)
        if ball["round"] not in self.round_starts:
            self.round_starts[ball["round"]] = ball["seq"]
            stale = [r for r in self.round_starts if r <= ball["round"] - settings.replay_rounds]
            for r in stale:
                del self.round_starts[r]
            if stale:
                self.log.drop_before(min(self.round_starts.values()))
        self.state = state
        self.log.append(ball["seq"], dumps(ball))
        if ball["matchEnd"]:
            self.previous = self._round_result(state)

    async def receive(self, ball: Ball) -> None:
        """A ball bowled by another server, via Redis."""
        if ball["seq"] == self.log.last + 1 and not self._busy.locked():
            self._take(ball)
            hub.ball_added(self.id)
        elif ball["seq"] > self.log.last:
            await self.catch_up()

    # ---- the loop --------------------------------------------------------
    async def run(self) -> None:
        due = time.monotonic()
        while True:
            try:
                if not self.leader:
                    self.leader = await self._take_lease()
                    await self.catch_up()
                    if not self.leader:
                        await asyncio.sleep(2 if bus.connected else 0.5)
                        continue
                    log.info("%s: this server is bowling, from seq %d", self.id, self.log.last + 1)
                    due = time.monotonic()
                command = await self._wait(due)
                if command:
                    await self._execute(command)
                elif time.time() < self.paused_until:
                    if not await self._take_lease():
                        raise LostLease
                    due = time.monotonic() + 0.5
                    continue
                else:
                    await asyncio.sleep(min(self.log.loading(), self.patience))
                    await self.bowl()
                due = max(due + self.interval, time.monotonic()) if not command else time.monotonic() + self.interval
            except asyncio.CancelledError:
                raise
            except LostLease:
                log.warning("%s: another server took over", self.id)
                self.leader = False
            except Exception:
                log.exception("%s: ball failed, retrying", self.id)
                self.leader = False
                await asyncio.sleep(0.5)

    async def _wait(self, due: float) -> dict[str, Any] | None:
        try:
            return await asyncio.wait_for(self.commands.get(), max(0.001, due - time.monotonic()))
        except TimeoutError:
            return None

    async def _take_lease(self) -> bool:
        now = time.time()
        async with WriteSession() as s:
            r = await s.execute(
                update(Match)
                .where(Match.id == self.id, or_(Match.leader_id == SERVER_ID, Match.leader_until < now))
                .values(leader_id=SERVER_ID, leader_until=now + self.lease_seconds)
            )
            await s.commit()
        return cast("CursorResult[Any]", r).rowcount == 1

    async def release(self) -> None:
        async with WriteSession() as s:
            await s.execute(
                update(Match).where(Match.id == self.id, Match.leader_id == SERVER_ID).values(leader_until=0)
            )
            await s.commit()

    async def bowl(self, force: str | None = None) -> Ball:
        began, busy = time.monotonic(), time.process_time()
        with door.ball():
            ball = await self._bowl(force)
            saved = time.monotonic() - began
            hub.ball_added(self.id)
            for _ in range(2):
                await asyncio.sleep(0)  # now it goes out to every fan
        if (sent := time.monotonic() - began) > SLOW:
            # Hardly any work means that it waited for the database. Much of it, that others had the processor.
            log.warning(
                "%s: ball %d was slow: saved after %.2f s, sent after %.2f s, %.2f s of them at work",
                self.id,
                ball["seq"],
                saved,
                sent,
                time.process_time() - busy,
            )
        await bus.publish({"matchId": self.id, "data": {"type": "ball", "ball": ball}})
        for hook in (self._announce_settlement, *self.after_ball):
            self.spawn(hook(self, ball))
        return ball

    async def _bowl(self, force: str | None) -> Ball:
        """One ball, saved in the database together with everything that follows from it."""
        async with self._busy:
            state = self.state
            if state.finished:
                last = state.last_seq
                state = MatchState(self.fixture, state.round + 1)
                state.last_seq = last
            nxt, ball = state.play(next_delivery(state, self.rng, force), at=now_ms())
            # Saved with the ball, so no crash can leave one without a line. The AI may replace it later.
            ball["commentary"], ball["commentarySource"] = engine.generate(ball, nxt.balls).text, "rules"

            async with BallSession() as s:
                m = (await s.execute(select(Match).where(Match.id == self.id).with_for_update())).scalar_one()
                if m.leader_id != SERVER_ID or m.last_seq != ball["seq"] - 1:
                    raise LostLease
                m.leader_until = time.time() + self.lease_seconds
                m.last_seq = ball["seq"]
                m.open_round, m.open_innings, m.open_over = nxt.open_over()
                s.add(
                    BallRow(
                        match_id=self.id,
                        seq=ball["seq"],
                        round=ball["round"],
                        innings=ball["innings"],
                        over=ball["over"],
                        payload=dumps(ball),
                        commentary=ball["commentary"],
                        commentary_source=ball["commentarySource"],
                    )
                )
                await predictions.settle(s, ball)
                if ball["matchEnd"]:
                    s.add(RoundResult(match_id=self.id, round=ball["round"], payload=dumps(self._round_result(nxt))))
                    await s.execute(
                        delete(BallRow).where(
                            BallRow.match_id == self.id, BallRow.round <= ball["round"] - settings.keep_rounds
                        )
                    )
                await s.commit()
            self._take(ball, nxt)
            self.bowled += 1
        return ball

    def spawn(self, coro: Awaitable[None]) -> None:
        async def guarded() -> None:
            try:
                await coro
            except Exception:
                log.exception("background work after a ball failed")

        t = asyncio.create_task(guarded())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def _announce_settlement(self, _: Runner, ball: Ball) -> None:
        if ball["overEnd"]:
            await self.publish(
                {
                    "type": "settled",
                    "round": ball["round"],
                    "innings": ball["innings"],
                    "over": ball["over"],
                    "runs": ball["overRuns"],
                    "bucket": bucket_for(ball["overRuns"]),
                    "model": self.state.model_record(),
                    "leaderboard": await predictions.leaderboard(self.id, limit=20),
                }
            )

    def model_pick(self, round_no: int, innings: int, over: int) -> str:
        """The model's prediction. The first over of the next match may be open already, and there is nothing to go by yet."""
        return (
            self.state.model_pick(innings, over)
            if round_no == self.state.round
            else MatchState(self.fixture, round_no).model_pick(innings, over)
        )

    async def publish(self, data: dict[str, Any], room_id: str | None = None) -> None:
        await bus.publish({"matchId": self.id, "roomId": room_id, "data": data})

    # ---- admin -----------------------------------------------------------
    async def _execute(self, c: dict[str, Any]) -> None:
        action = c["action"]
        if action == "ball":
            await self.bowl(c.get("outcome"))
        elif action == "speed":
            self.speed = c["speed"]
            async with WriteSession() as s:
                await s.execute(update(Match).where(Match.id == self.id).values(speed=self.speed))
                await s.commit()
        elif action == "pause":
            self.paused_until = time.time() + PAUSE_LIMIT
        elif action == "resume":
            self.paused_until = 0
        elif action == "restart":
            await self._restart()

    async def _restart(self) -> None:
        async with self._busy:
            state = self.state.copy()
            if state.finished or not state.balls:
                return
            state.result = {"winner": None, "text": "Match restarted by admin"}
            async with WriteSession() as s:
                m = (await s.execute(select(Match).where(Match.id == self.id).with_for_update())).scalar_one()
                if m.leader_id != SERVER_ID:
                    raise LostLease
                m.open_round, m.open_innings, m.open_over = state.open_over()
                await s.execute(
                    update(Prediction)
                    .where(Prediction.match_id == self.id, Prediction.round == state.round, Prediction.status == "open")
                    .values(status="void")
                )
                await s.commit()
            self.state = state
        await self.bowl()

    # ---- views -------------------------------------------------------------
    def _round_result(self, st: MatchState) -> dict[str, Any]:
        return {
            "round": st.round,
            "result": st.result,
            "innings": [
                {"battingTeam": i.batting, "runs": i.runs, "wickets": i.wickets, "balls": i.balls} for i in st.innings
            ],
        }


runners: dict[str, Runner] = {f.id: Runner(f) for f in FIXTURES}


async def handle_event(event: dict[str, Any]) -> None:
    """Every event, from this server or another, ends up here."""
    runner = runners.get(event["matchId"])
    if not runner:
        return
    data = event["data"]
    kind = data["type"]
    if kind == "ball":
        await runner.receive(data["ball"])
        return
    if kind == "command":
        if runner.leader:
            await runner.commands.put(data["command"])
        return
    if kind == "presence":
        presence.record(runner.id, data["server"], data["count"], data.get("looking", data["count"]))
        return
    if kind == "commentary":
        for line in data["lines"]:
            runner.log.set_commentary(line["seq"], line["text"], line["source"])
    if kind == "summary":
        runner.summaries = [
            data["summary"],
            *(
                s
                for s in runner.summaries
                if (s["round"], s["innings"]) != (data["summary"]["round"], data["summary"]["innings"])
            ),
        ][:4]
    hub.send(runner.id, data, event.get("roomId"))


async def recent_results(match_id: str, limit: int = 5) -> list[dict[str, Any]]:
    async with Session() as s:
        rows = (
            await s.execute(
                select(RoundResult.payload)
                .where(RoundResult.match_id == match_id)
                .order_by(RoundResult.round.desc())
                .limit(limit)
            )
        ).scalars()
        return [json.loads(p) for p in rows]


async def ball_count() -> int:
    async with Session() as s:
        return (await s.execute(select(func.count()).select_from(BallRow))).scalar_one()
