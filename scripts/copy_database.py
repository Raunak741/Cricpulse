"""Copy everything from one database to another: a backup, or the move to a new host.

    python scripts/copy_database.py "postgresql://..." backup.db      a backup, as one SQLite file
    python scripts/copy_database.py backup.db "postgresql://..."      and back, also to another host
    python scripts/copy_database.py --look backup.db                  what is in there

Addresses are taken as hosts show them. The target has to be empty. Tables that the app needs are made, and everything
is written in one transaction: either all of it arrives, or nothing. The app may go on while a backup is taken, since it
is read from one moment. For a move, stop the app first, or the last minutes stay behind.

A backup holds e-mail addresses and hashed passwords. Keep it where nobody else gets at it.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import Connection, func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import for_asyncpg  # noqa: E402
from app.db import Base  # noqa: E402

AT_ONCE = 1000
TABLES = Base.metadata.sorted_tables  # those that others refer to come first


def open_database(where: str) -> AsyncEngine:
    if where.startswith(("postgres://", "postgresql://")):
        return create_async_engine(for_asyncpg(where), isolation_level="REPEATABLE READ")
    return create_async_engine(f"sqlite+aiosqlite:///{Path(where).resolve().as_posix()}")


def missing(conn: Connection) -> set[tuple[str, str]]:
    """Columns that this version of the app has and an older database does not: they get their default."""
    from sqlalchemy import inspect

    there = {t: {c["name"] for c in inspect(conn).get_columns(t)} for t in inspect(conn).get_table_names()}
    return {(t.name, c.name) for t in TABLES for c in t.columns if c.name not in there.get(t.name, set())}


async def count(engine: AsyncEngine) -> dict[str, int]:
    async with engine.connect() as c:
        gone = await c.run_sync(missing)
        whole = [t for t in TABLES if any((t.name, col.name) not in gone for col in t.columns)]
        return {t.name: (await c.execute(select(func.count()).select_from(t))).scalar_one() for t in whole}


async def copy(source: AsyncEngine, target: AsyncEngine) -> dict[str, int]:
    done = {}
    async with source.connect() as old, target.begin() as new:
        gone = await old.run_sync(missing)
        await new.run_sync(Base.metadata.create_all)
        for table in TABLES:
            if (await new.execute(select(func.count()).select_from(table))).scalar_one():
                raise SystemExit(f"The target is not empty: there is something in {table.name}. Nothing was copied.")
        for table in TABLES:
            columns = [c for c in table.columns if (table.name, c.name) not in gone]
            done[table.name] = 0
            if not columns:
                continue
            rows = (await old.execute(select(*columns).order_by(*table.primary_key.columns))).mappings()
            while batch := [dict(r) for r in rows.fetchmany(AT_ONCE)]:
                await new.execute(table.insert(), batch)
                done[table.name] += len(batch)
            key = table.autoincrement_column
            if (
                key is not None and done[table.name] and new.dialect.name == "postgresql"
            ):  # or the next row would get a number that is taken
                await new.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{table.name}', '{key.name}'), (SELECT max({key.name}) FROM {table.name}))"
                    )  # noqa: S608
                )
    return done


async def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("source")
    a.add_argument("target", nargs="?")
    a.add_argument("--look", action="store_true", help="only count what is in the source")
    o = a.parse_args()
    if not o.source.startswith("postgres") and not Path(o.source).exists():
        raise SystemExit(f"There is no file {o.source}")
    if not o.look and not o.target:
        a.error("where to? Give a target, or --look")
    source = open_database(o.source)
    if o.look:
        rows = await count(source)
    else:
        target = open_database(o.target)
        rows = await copy(source, target)
        arrived = await count(target)
        if arrived != rows:
            raise SystemExit(f"Something did not arrive: {rows} went, {arrived} came")
        await target.dispose()
    await source.dispose()
    print("\n".join(f"{n:>8}  {name}" for name, n in rows.items()))
    if not o.look:
        print("Copied, and counted again in the target.")


if __name__ == "__main__":
    asyncio.run(main())
