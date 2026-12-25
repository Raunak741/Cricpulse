"""Who goes first when the server is busy: the ball."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterator


class Door:
    """Lets visitors in one after the other, and nobody while a ball is on its way to the fans.

    Fifty requests at the same moment would otherwise all stand in line before the ball, and on a weak server that line
    is a second long. Those already inside go on.
    """

    PATIENCE = 0.5  # seconds. Should a ball ever hang, in the database for instance, the door opens again

    def __init__(self) -> None:
        self.turn, self.clear, self.balls = asyncio.Lock(), asyncio.Event(), 0
        self.clear.set()

    @contextlib.contextmanager
    def ball(self) -> Iterator[None]:
        self.balls += 1
        self.clear.clear()
        try:
            yield
        finally:
            self.balls -= 1
            if not self.balls:
                self.clear.set()

    async def after_the_ball(self) -> None:
        """Returns when no ball is on its way."""
        if not self.clear.is_set():
            try:
                await asyncio.wait_for(self.clear.wait(), self.PATIENCE)
            except TimeoutError:
                self.clear.set()  # once for everybody in line, not half a second for each

    async def enter(self) -> None:
        async with self.turn:
            await self.after_the_ball()
            await asyncio.sleep(0)  # whatever is ready, such as a ball whose time has come, has its turn now


door = Door()
