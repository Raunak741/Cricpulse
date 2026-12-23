"""Brings an older database up to date with the models.

`create_all` makes tables that are missing and never touches one that is there. So a column that was added to a model
later is missing in every database made before. `migrate` compares the two and adds what is missing, before the server
answers its first request. All in one transaction: if something fails, nothing is half done and the server does not start.
Of two servers that start together, the second waits for the first and then finds nothing to do.

A new column needs a default on the server's side or must allow NULL: there are rows already, and during a deploy the
old server is still writing some. Renaming or dropping a column is not covered. That would take two releases anyway,
and would be the moment for a tool such as Alembic.
"""

from __future__ import annotations

import logging

from sqlalchemy import Connection, inspect, text
from sqlalchemy.schema import CreateColumn

from .db import IS_SQLITE, Base, engine

log = logging.getLogger("cricpulse")


def add_missing_columns(conn: Connection) -> list[str]:
    added = []
    for table in Base.metadata.sorted_tables:
        there = {c["name"] for c in inspect(conn).get_columns(table.name)}
        for column in table.columns:
            if column.name in there:
                continue
            if not column.nullable and column.server_default is None:
                raise RuntimeError(
                    f"{table.name}.{column.name} cannot be added to a table with rows: give it a server_default or let it be NULL"
                )
            conn.execute(
                text(f"ALTER TABLE {table.name} ADD COLUMN {CreateColumn(column).compile(dialect=conn.dialect)}")
            )
            added.append(f"{table.name}.{column.name}")
    return added


async def migrate() -> None:
    async with engine.execution_options(writes=True).begin() as conn:
        if not IS_SQLITE:  # SQLite lets one writer in at a time anyway
            await conn.execute(text("SELECT pg_advisory_xact_lock(710741)"))
        await conn.run_sync(Base.metadata.create_all)
        if added := await conn.run_sync(add_missing_columns):
            log.info("added to the database: %s", ", ".join(added))
