""" AM 18/Jul/26
Setup and deployment actions for the project.

Usage:
    uv run python -m app.installation           create tables (refuses if they exist)
    uv run python -m app.installation --force   drop and recreate all tables
    uv run python -m app.installation --demo    (re)create demo.db and demo-incidents/ (app/demo.py)

WE DO NOT NEED ASYNCH IN THIS FILE.
Please note that we are using asyncio here, but do not need it actually. 
This is because we have the notation for asyncio in config.py "sqlite+aiosqlite:///...",
but for synchronous approach we must use the notation "sqlite:///...". We do not want to support 
two notations, so just used the asynchronous approach in this script.
"""

import argparse
import asyncio
import shutil
import sys

from sqlalchemy import insert, inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.assistant.incidents import IncidentNote, IncidentStore
from app.database import engine
from app.demo import DEMO_DATABASE_URL, DEMO_DB_PATH, DEMO_INCIDENTS_PATH, build_demo
from app.models import Base, CheckResult, Site


def _existing_tables(sync_conn) -> set[str]:
    return set(inspect(sync_conn).get_table_names())


async def init_tables(force: bool) -> int:
    async with engine.begin() as conn:
        existing = await conn.run_sync(_existing_tables)
        expected = set(Base.metadata.tables)

        print(f"Checking if the following tables exist: {', '.join(sorted(expected))}\n"
            f"Found these tables: {', '.join(sorted(existing)) or '(none)'}")

        # AM 19/Jul/26 - looking for crossing in table names. 
        # If there are other tables exist, we don't care about them
        found = sorted(existing & expected)

        if found:
            if force:
                # AM 18/Jul/26 - explicit destructive path, only reachable via --force
                await conn.run_sync(Base.metadata.drop_all)
                print("Existing tables dropped (--force), all data erased.")
            else:
                print(
                    f"Tables already exist: {', '.join(found)}. "
                    "Use --force to drop and recreate them (ALL DATA WILL BE LOST)."
                )
                return 1

        await conn.run_sync(Base.metadata.create_all)
    print("Database initialized.")
    return 0


# AM 07/Dec/26 - the demo database and notes, made from scratch on every run. Its own
# engine on the fixed demo path: DATABASE_URL and INCIDENTS_PATH are not read here, so
# a forgotten environment variable cannot send made-up incidents into the real data
async def seed_demo() -> int:
    data        = build_demo()
    demo_engine = create_async_engine( DEMO_DATABASE_URL )
    try:
        async with demo_engine.begin() as conn:
            await conn.run_sync( Base.metadata.drop_all )
            await conn.run_sync( Base.metadata.create_all )
            await conn.execute( insert( Site ), data.sites )
            await conn.execute( insert( CheckResult ), data.checks )
    finally:
        await demo_engine.dispose()

    # AM 07/Dec/26 - Chroma has no "delete everything", so the old folder goes away
    # whole. No ignore_errors: a store held open by a running ask.py must fail loudly,
    # not leave the old notes in place
    if DEMO_INCIDENTS_PATH.exists():
        shutil.rmtree( DEMO_INCIDENTS_PATH )
    store = IncidentStore( DEMO_INCIDENTS_PATH )
    for note in data.notes:
        store.add( IncidentNote( **note ) )

    print( f"Demo database: {DEMO_DB_PATH} ({len( data.sites )} sites, {len( data.checks )} checks)\n"
           f"Demo notes:    {DEMO_INCIDENTS_PATH} ({store.count()} notes)\n"
           "Ask about it:  uv run python scripts/ask.py --demo" )
    return 0


# AM 07/Dec/26 - --force and --demo exclude each other: one is about the real database,
# the other never touches it
def main() -> None:
    parser = argparse.ArgumentParser( description = "Initialize the project database." )
    group  = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--force",
        action = "store_true",
        help   = "drop and recreate all tables (ALL DATA WILL BE LOST)",
    )
    group.add_argument(
        "--demo",
        action = "store_true",
        help   = "(re)create the demo database and incident notes; the real database is not touched",
    )
    args = parser.parse_args()
    if args.demo:
        sys.exit( asyncio.run( seed_demo() ) )
    sys.exit( asyncio.run( init_tables( force = args.force ) ) )


if __name__ == "__main__":
    main()
