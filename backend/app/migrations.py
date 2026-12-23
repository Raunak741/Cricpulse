"""Changes to tables that already exist.

`create_all` makes tables that are missing and never touches one that is there. So a change to an existing table is also
a step in this list. A new database is made from the models and starts at the last step. An older one takes the steps it
has not had, in order, in one transaction with the number it has reached: a step that fails leaves nothing half done, and
the server does not start. Of two servers that start together, the second waits for the first.

Steps are only ever added at the end. During a deploy the old server is still running, so a step must not take away what
that one needs: add a column now, stop using the old one, and drop it in a later release.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, text

from .db import IS_SQLITE, Base, Kv, engine

log = logging.getLogger("cricpulse")
KEY = "schema"
STEPS: tuple[str, ...] = (
    "ALTER TABLE users ADD COLUMN sign_in INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN recovery_hash VARCHAR(64)",
)


async def migrate() -> None:
    async with engine.execution_options(writes=True).begin() as conn:
        if not IS_SQLITE:  # SQLite lets one writer in at a time anyway
            await conn.execute(text("SELECT pg_advisory_xact_lock(710741)"))
        existed = await conn.run_sync(lambda c: inspect(c).has_table("users"))
        await conn.run_sync(Base.metadata.create_all)
        reached = (await conn.execute(Kv.__table__.select().where(Kv.key == KEY))).first()
        done = int(reached.value) if reached else 0 if existed else len(STEPS)
        for n, step in enumerate(STEPS[done:], done + 1):
            await conn.execute(text(step))
            log.info("database step %d of %d: %s", n, len(STEPS), step)
        if reached is None:
            await conn.execute(Kv.__table__.insert().values(key=KEY, value=str(len(STEPS))))
        elif done < len(STEPS):
            await conn.execute(Kv.__table__.update().where(Kv.key == KEY).values(value=str(len(STEPS))))
