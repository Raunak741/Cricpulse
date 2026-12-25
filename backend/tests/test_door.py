"""A ball goes before every request that has not begun yet."""

import asyncio
import time

from app.door import Door


def test_nobody_comes_in_while_a_ball_is_on_its_way():
    async def go():
        door, order = Door(), []

        async def visitor(n):
            await door.enter()
            order.append(n)

        with door.ball(), door.ball():  # both matches can bowl at the same moment
            visitors = [asyncio.create_task(visitor(n)) for n in range(5)]
            await asyncio.sleep(0.05)
            order.append("balls")
        await asyncio.gather(*visitors)
        return order

    assert asyncio.run(go()) == ["balls", 0, 1, 2, 3, 4]


def test_a_rush_does_not_stand_in_line_before_the_ball():
    """Fifty requests of 4 ms each arrive just before a ball. Without the door it would wait for all of them."""

    async def go():
        door, began = Door(), time.perf_counter()

        async def visitor():
            await door.enter()
            time.sleep(0.004)  # reading the request is work for the processor
            await asyncio.sleep(0)

        visitors = [asyncio.create_task(visitor()) for _ in range(50)]
        await asyncio.sleep(0)
        with door.ball():
            for _ in range(5):  # a ball needs the database a few times
                await asyncio.sleep(0)
            late = time.perf_counter() - began
        await asyncio.gather(*visitors)
        return late, time.perf_counter() - began

    late, all_done = asyncio.run(go())
    assert late < 0.05 < 0.2 <= all_done


def test_a_ball_that_hangs_does_not_lock_everybody_out():
    async def go():
        door = Door()
        door.PATIENCE = 0.1
        began = time.perf_counter()
        with door.ball():
            await asyncio.gather(*(door.enter() for _ in range(50)))
            waited = time.perf_counter() - began
        with door.ball():  # and the next ball goes first again
            visitor = asyncio.create_task(door.enter())
            await asyncio.sleep(0.02)
            assert not visitor.done()
        await visitor
        return waited

    assert 0.09 < asyncio.run(go()) < 0.5


def test_no_password_is_hashed_while_a_ball_is_on_its_way(monkeypatch):
    """50 people sign up at once. Each hash is pure work for the processor, and a weak server has none to spare for a ball."""
    from app import security

    order = []

    def hash_it(password):
        time.sleep(0.01)
        order.append(password)
        return password

    async def go():
        door = Door()
        monkeypatch.setattr(security, "door", door)
        monkeypatch.setattr(security, "_turn", asyncio.Lock())
        monkeypatch.setattr(security, "_hasher", type("H", (), {"hash": staticmethod(hash_it)})())
        people = [asyncio.create_task(security.hash_password(str(n))) for n in range(6)]
        await asyncio.sleep(0.025)
        with door.ball():
            began = len(order)
            await asyncio.sleep(0.1)
            order.append("ball")
        await asyncio.gather(*people)
        return began

    began = asyncio.run(go())
    assert order.index("ball") <= began + 1, "at most the one that was at it already"
    assert [x for x in order if x != "ball"] == [str(n) for n in range(6)], (
        "and all of them in the end, first come first served"
    )


def test_a_request_that_is_inside_does_not_take_the_database_while_a_ball_is_on_its_way(monkeypatch):
    """A ball needs the database five times. Behind 50 people who log in, each time took 0.2 seconds on the weak server."""
    from app import db

    order = []

    async def request(n):
        async with db.Session():
            order.append(n)

    async def go():
        door = Door()
        monkeypatch.setattr(db, "door", door)
        with door.ball():
            requests = [asyncio.create_task(request(n)) for n in range(20)]
            for _ in range(5):
                async with db.BallSession():
                    await asyncio.sleep(0)
            order.append("ball")
        await asyncio.gather(*requests)

    asyncio.run(go())
    assert order[0] == "ball" and sorted(order[1:]) == list(range(20))
