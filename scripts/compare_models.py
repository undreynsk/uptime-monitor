""" AM 01/Dec/26
Runs the same questions through the real assistant loop on two Groq models and
prints, for each: which tools were called with which arguments, the answer, the
time. The data is a seeded in-memory database with known numbers, printed first
as ground truth, so every answer can be checked by eye. monitor.db is not touched.

Run: uv run python scripts/compare_models.py
Costs about 30 requests of the free Groq quota.
"""

import asyncio
import sys
import time
from datetime import timedelta
from pathlib import Path

# AM 01/Dec/26 - makes "app" importable when the script is started by its path
sys.path.insert( 0, str( Path( __file__ ).resolve().parent.parent ) )

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool                                      # noqa: E402

from app import crud                                                        # noqa: E402
from app.assistant.agent import AssistantNotConfigured, ask, build_model    # noqa: E402
from app.models import Base, CheckResult, Site, utcnow                      # noqa: E402

MODELS = [ "openai/gpt-oss-120b", "qwen/qwen3.8-27b" ]

QUESTIONS = [
    "What was the uptime of shop.example.com over the last 24 hours?",
    "The API site looked unstable this week. Give me its uptime for the last 7 days "
    "and show its 5 most recent checks.",
    "Which sites are down right now?",
    "Why did the shop go down in the last 24 hours? Were the failures timeouts or server errors?",
    "What is the uptime of site 99?",
    "Как дела у example.com за неделю?",
]

# AM 01/Dec/26 - pause between questions: the free tier counts tokens per minute
PAUSE_SECONDS = 8


# AM 01/Dec/26 - a throwaway database in memory, the same trick as tests/conftest.py
async def make_database() -> async_sessionmaker:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass    = StaticPool,
        connect_args = { "check_same_thread": False },
    )
    async with engine.begin() as connection:
        await connection.run_sync( Base.metadata.create_all )
    return async_sessionmaker( engine, expire_on_commit = False )


# AM 01/Dec/26 - 7 days of checks every 30 minutes for three sites with known stories:
# example.com is always up, the shop had a timeout outage 18-20 hours ago,
# the API had scattered 503s three days ago and is down with 503 right now
async def seed( session_factory: async_sessionmaker ) -> None:
    now = utcnow()
    async with session_factory() as session:
        sites = [
            Site( url = "https://example.com/",      name = "Example" ),
            Site( url = "https://shop.example.com/", name = "Shop" ),
            Site( url = "https://api.example.com/",  name = "API" ),
        ]
        session.add_all( sites )
        await session.flush()

        for step in range( 7 * 48 ):
            at = now - timedelta( minutes = 30 * step )
            session.add( CheckResult( site_id = sites[ 0 ].id, checked_at = at, is_up = True,
                                      status_code = 200, response_time_ms = 110.0 + step % 7 * 5,
                                      error = None ) )

            shop_down = timedelta( hours = 18 ) <= now - at <= timedelta( hours = 20 )
            session.add( CheckResult( site_id = sites[ 1 ].id, checked_at = at, is_up = not shop_down,
                                      status_code = None if shop_down else 200,
                                      response_time_ms = None if shop_down else 240.0,
                                      error = "timeout" if shop_down else None ) )

            api_down = step < 3 or 140 <= step < 146
            session.add( CheckResult( site_id = sites[ 2 ].id, checked_at = at, is_up = not api_down,
                                      status_code = 503 if api_down else 200,
                                      response_time_ms = 90.0 if api_down else 180.0,
                                      error = "http_503" if api_down else None ) )
        await session.commit()


# AM 01/Dec/26 - the numbers a correct answer must contain, straight from crud
async def print_ground_truth( session_factory: async_sessionmaker ) -> None:
    print( "ground truth (ids, uptime 24h / 168h, last check):" )
    async with session_factory() as session:
        for site, check in await crud.list_sites_with_last_check( session ):
            day  = await crud.get_stats_for_site( session, site_id = site.id, hours = 24 )
            week = await crud.get_stats_for_site( session, site_id = site.id, hours = 168 )
            print( f"  id={site.id} {site.url:28} 24h {day.uptime_percent}% "
                   f"({day.checks_failed}/{day.checks_total} failed), "
                   f"168h {week.uptime_percent}% ({week.checks_failed}/{week.checks_total} failed), "
                   f"last: {'up' if check.is_up else 'DOWN ' + str( check.error )}" )


# AM 01/Dec/26 - every model gets every question; errors are printed, not raised,
# so one failed run does not hide the rest of the comparison
async def main() -> None:
    # AM 01/Dec/26 - a missing key is the one error that is the same for every run, so it
    # is checked once up front: inside the loop below it would be printed 12 times, with
    # a pause after each. build_model() is the same check ask() does, not a copy of it.
    try:
        build_model()
    except AssistantNotConfigured as error:
        sys.exit( str( error ) )

    session_factory = await make_database()
    await seed( session_factory )
    await print_ground_truth( session_factory )

    for model in MODELS:
        print( f"\n{'=' * 30} {model} {'=' * 30}" )
        for number, question in enumerate( QUESTIONS, start = 1 ):
            print( f"\n[{number}] {question}" )
            started = time.monotonic()
            try:
                result = await ask( question, session_factory = session_factory, model_name = model )
            except Exception as error:
                print( f"    FAILED after {time.monotonic() - started:.1f}s: {type( error ).__name__}: {error}" )
                await asyncio.sleep( PAUSE_SECONDS )
                continue
            print( f"    {time.monotonic() - started:.1f}s, tool calls: {len( result.tool_calls )}" )
            for call in result.tool_calls:
                print( f"      {call.name}( {call.args} )" )
            for line in result.answer.strip().splitlines():
                print( f"    > {line}" )
            await asyncio.sleep( PAUSE_SECONDS )


asyncio.run( main() )
