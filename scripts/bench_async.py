""" AM 01/Dec/26
Measures why the scheduler is async: the same 50 real sites checked one by one,
then concurrently, with the real check_site and the real settings.

Run from the project root: uv run python scripts/bench_async.py
Sends about 150 GET requests to public sites, so it is not part of pytest.
"""

import asyncio
import sys
import time
from pathlib import Path

import httpx

# AM 01/Dec/26 - makes "app" importable when the script is started by its path
sys.path.insert( 0, str( Path( __file__ ).resolve().parent.parent ) )

from app.config import settings                          # noqa: E402
from app.monitor.checker import CheckOutcome, check_site  # noqa: E402

URLS = [
    "https://www.python.org/",     "https://pypi.org/",             "https://github.com/",
    "https://gitlab.com/",         "https://www.wikipedia.org/",    "https://www.mozilla.org/",
    "https://www.debian.org/",     "https://ubuntu.com/",           "https://www.kernel.org/",
    "https://www.apache.org/",     "https://nginx.org/",            "https://www.postgresql.org/",
    "https://www.sqlite.org/",     "https://www.docker.com/",       "https://fastapi.tiangolo.com/",
    "https://readthedocs.org/",    "https://stackoverflow.com/",    "https://www.w3.org/",
    "https://www.ietf.org/",       "https://www.gnu.org/",          "https://www.rust-lang.org/",
    "https://go.dev/",             "https://nodejs.org/",           "https://www.npmjs.com/",
    "https://archlinux.org/",      "https://fedoraproject.org/",    "https://www.freebsd.org/",
    "https://www.openbsd.org/",    "https://www.cloudflare.com/",   "https://example.com/",
    "https://ya.ru/",              "https://mail.ru/",              "https://vk.com/",
    "https://habr.com/",           "https://www.ozon.ru/",          "https://www.avito.ru/",
    "https://www.rbc.ru/",         "https://ria.ru/",               "https://lenta.ru/",
    "https://2gis.ru/",            "https://hh.ru/",                "https://www.kinopoisk.ru/",
    "https://www.microsoft.com/",  "https://www.apple.com/",        "https://www.bing.com/",
    "https://duckduckgo.com/",     "https://www.jetbrains.com/",    "https://code.visualstudio.com/",
    "https://www.djangoproject.com/", "https://www.sqlalchemy.org/",
]


# AM 01/Dec/26 - a fresh client per mode with the scheduler's own options, so neither
# mode reuses the other's open connections
def _new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient( timeout = settings.request_timeout_seconds, follow_redirects = True )


# AM 01/Dec/26 - mode 1: what synchronous code would do, next site only after the previous one
async def run_sequential() -> list[ CheckOutcome ]:
    async with _new_client() as client:
        return [ await check_site( client, url ) for url in URLS ]


# AM 01/Dec/26 - mode 2: what the scheduler does, all checks at once behind a semaphore
async def run_concurrent() -> list[ CheckOutcome ]:
    semaphore = asyncio.Semaphore( settings.max_concurrent_checks )

    # AM 01/Dec/26 - one check that waits for a free semaphore slot first
    async def guarded( client: httpx.AsyncClient, url: str ) -> CheckOutcome:
        async with semaphore:
            return await check_site( client, url )

    async with _new_client() as client:
        return await asyncio.gather( *( guarded( client, url ) for url in URLS ) )


# AM 01/Dec/26 - runs one mode and returns its wall time together with the outcomes
async def timed( mode ) -> tuple[ float, list[ CheckOutcome ] ]:
    started  = time.monotonic()
    outcomes = await mode()
    return time.monotonic() - started, outcomes


# AM 01/Dec/26 - one line of the report for a mode
def report( label: str, elapsed: float, outcomes: list[ CheckOutcome ] ) -> None:
    up = sum( outcome.is_up for outcome in outcomes )
    print( f"{label:12} {elapsed:6.2f} s   up {up}/{len( outcomes )}" )


# AM 01/Dec/26 - warm-up first, so DNS caching does not favour whichever mode runs second
async def main() -> None:
    print( f"{len( URLS )} sites, timeout {settings.request_timeout_seconds} s, "
           f"max concurrent {settings.max_concurrent_checks}" )
    print( "warm-up (not measured)..." )
    await run_concurrent()

    sequential_time, sequential = await timed( run_sequential )
    concurrent_time, concurrent = await timed( run_concurrent )

    # AM 01/Dec/26 - the sum of single response times is what sequential mode can
    # never beat; concurrent mode is bounded by the slowest sites instead
    answered = [ outcome.response_time_ms for outcome in concurrent if outcome.response_time_ms is not None ]

    print()
    report( "sequential", sequential_time, sequential )
    report( "concurrent", concurrent_time, concurrent )
    print( f"speed-up     {sequential_time / concurrent_time:6.1f} x" )
    if answered:
        print( f"slowest single answer: {max( answered ) / 1000:.2f} s, "
               f"sum of all answers: {sum( answered ) / 1000:.2f} s" )


asyncio.run( main() )
