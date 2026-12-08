"""Demo data for the assistant: five made-up sites, 60 days of checks with incidents
in them, and notes on some of those incidents.

This module only builds the data; app.installation --demo writes it to demo.db and
demo-incidents/, and scripts/ask.py --demo points the assistant at them.

Everything is placed relative to the moment of seeding, so "yesterday" in the data is
yesterday on the day it is shown. Windows and notes take their dates from the same
constants, so a note always matches the checks it describes.

Must not import app.config: scripts/ask.py imports the paths from here before it sets
DATABASE_URL and INCIDENTS_PATH, and settings are read once, at import time.
"""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.models import utcnow

# AM 07/Dec/26 - fixed paths in the project root, never taken from settings: a forgotten
# environment variable must not send made-up incidents into the real monitor.db
ROOT                = Path( __file__ ).resolve().parent.parent
DEMO_DB_PATH        = ROOT / "demo.db"
DEMO_DATABASE_URL   = f"sqlite+aiosqlite:///{DEMO_DB_PATH.as_posix()}"
DEMO_INCIDENTS_PATH = ROOT / "demo-incidents"

DAYS     = 60                          # AM 07/Dec/26 - history length
INTERVAL = timedelta( minutes = 5 )    # AM 07/Dec/26 - one check per site every 5 minutes
SEED     = 42                          # AM 07/Dec/26 - same response times on every run

# AM 07/Dec/26 - when the incidents happened, in days before the day of seeding.
# shop has the same night timeouts twice, with a note on the first time only: the
# assistant has to connect last week's checks to the old note by meaning
SHOP_NIGHTS_FIRST = ( 41, 40, 39 )
SHOP_NIGHTS_AGAIN = ( 6, 5, 4 )
API_TLS_DAY       = 20
BLOG_DNS_DAY      = 10
APP_DEPLOY_DAY    = 1                  # AM 07/Dec/26 - no note: a fresh case nobody wrote up yet
DOCS_SLOW_DAYS    = ( 3, 2 )


# AM 07/Dec/26 - one demo site; base_ms is its usual response time
@dataclass
class DemoSite:
    id:      int
    url:     str
    name:    str
    base_ms: int


# AM 07/Dec/26 - .example is a reserved domain: these sites cannot exist on the internet
SITES = [
    DemoSite( 1, "https://shop.example.com", "shop", 320 ),
    DemoSite( 2, "https://api.example.com",  "api",  140 ),
    DemoSite( 3, "https://blog.example.com", "blog", 450 ),
    DemoSite( 4, "https://app.example.com",  "app",  260 ),
    DemoSite( 5, "https://docs.example.com", "docs", 380 ),
]


# AM 07/Dec/26 - a stretch of time when the checks of one site went wrong in one way.
# kind: timeout, connect_error, http_502 (failures, as the checker tags them) or slow
@dataclass
class Window:
    site_id: int
    start:   datetime
    end:     datetime                  # AM 07/Dec/26 - exclusive
    kind:    str


# AM 07/Dec/26 - everything the demo consists of, as plain rows ready to insert
@dataclass
class DemoData:
    sites:  list[ dict[ str, Any ] ]
    checks: list[ dict[ str, Any ] ]
    notes:  list[ dict[ str, Any ] ]


# AM 07/Dec/26 - a moment on a day some days before today, in UTC
def _at( today: datetime, days_ago: int, hour: int, minute: int = 0 ) -> datetime:
    return today - timedelta( days = days_ago ) + timedelta( hours = hour, minutes = minute )


# AM 07/Dec/26 - ISO date of a day some days before today, as notes store it
def _date( today: datetime, days_ago: int ) -> str:
    return ( today - timedelta( days = days_ago ) ).date().isoformat()


# AM 07/Dec/26 - all incident windows, from the constants above
def _windows( today: datetime ) -> list[ Window ]:
    windows = [
        Window( 1, _at( today, n, 3 ), _at( today, n, 3, 15 ), "timeout" )
        for n in SHOP_NIGHTS_FIRST + SHOP_NIGHTS_AGAIN
    ]
    windows += [
        Window( 2, _at( today, API_TLS_DAY, 14 ),       _at( today, API_TLS_DAY, 17 ),     "connect_error" ),
        Window( 3, _at( today, BLOG_DNS_DAY, 8, 30 ),   _at( today, BLOG_DNS_DAY, 10, 30 ), "connect_error" ),
        Window( 4, _at( today, APP_DEPLOY_DAY, 16, 40 ), _at( today, APP_DEPLOY_DAY, 17 ),  "http_502" ),
    ]
    windows += [
        Window( 5, _at( today, n, 10 ), _at( today, n, 16 ), "slow" )
        for n in DOCS_SLOW_DAYS
    ]
    return windows


# AM 07/Dec/26 - the fields of one check, the same values the real checker would store
def _outcome( kind: str, base_ms: int, rng: random.Random ) -> dict[ str, Any ]:
    match kind:
        case "timeout" | "connect_error":
            return { "is_up": False, "status_code": None, "response_time_ms": None, "error": kind }
        case "http_502":
            return { "is_up": False, "status_code": 502, "response_time_ms": round( rng.uniform( 30, 80 ), 1 ), "error": kind }
        case "slow":
            # AM 07/Dec/26 - slow but below the 5 s request timeout, so the checks still pass
            return { "is_up": True, "status_code": 200, "response_time_ms": round( rng.uniform( 3500, 4800 ), 1 ), "error": None }
        case _:
            return { "is_up": True, "status_code": 200, "response_time_ms": round( base_ms * rng.uniform( 0.8, 1.3 ), 1 ), "error": None }


# AM 07/Dec/26 - notes on four of the five incidents, in English like every note
def _notes( today: datetime ) -> list[ dict[ str, Any ] ]:
    shop_from = _date( today, SHOP_NIGHTS_FIRST[ 0 ] )
    shop_to   = _date( today, SHOP_NIGHTS_FIRST[ -1 ] )
    api_day   = _date( today, API_TLS_DAY )
    blog_day  = _date( today, BLOG_DNS_DAY )
    docs_from = _date( today, DOCS_SLOW_DAYS[ 0 ] )
    docs_to   = _date( today, DOCS_SLOW_DAYS[ -1 ] )
    return [
        {
            "id":        "demo-shop-backup",
            "site_id":   1,
            "date_from": shop_from,
            "date_to":   shop_to,
            "tag":       "timeout",
            "text":      f"shop: from {shop_from} to {shop_to}, three nights in a row, every check "
                         "between 03:00 and 03:15 UTC timed out. Cause: the nightly database backup "
                         "locked the orders tables, and the shop stopped answering until the backup "
                         "finished. Fixed by moving the backup to the read replica.",
        },
        {
            "id":        "demo-api-tls",
            "site_id":   2,
            "date_from": api_day,
            "date_to":   api_day,
            "tag":       "tls",
            "text":      f"api: on {api_day} the API was unreachable for 3 hours, 14:00-17:00 UTC, "
                         "every check failed with connect_error. Cause: the TLS certificate expired; "
                         "its automatic renewal had been failing silently for weeks. Fixed by "
                         "renewing the certificate by hand and adding an expiry alert.",
        },
        {
            "id":        "demo-blog-dns",
            "site_id":   3,
            "date_from": blog_day,
            "date_to":   blog_day,
            "tag":       "dns",
            "text":      f"blog: on {blog_day} the blog was unreachable for 2 hours, 08:30-10:30 UTC, "
                         "checks failed with connect_error. Cause: the DNS records of the domain were "
                         "lost during a move to a new DNS provider, so the name did not resolve. "
                         "Fixed by restoring the records.",
        },
        {
            "id":        "demo-docs-slow",
            "site_id":   5,
            "date_from": docs_from,
            "date_to":   docs_to,
            "tag":       "slow",
            "text":      f"docs: on {docs_from} and {docs_to}, 10:00-16:00 UTC, responses took 3.5-4.8 s "
                         "instead of the usual 0.4 s, but the site stayed up. Cause: the search index "
                         "was being rebuilt on the same server. Fixed by moving the rebuild to the night.",
        },
    ]


# AM 07/Dec/26 - builds the whole demo for the given moment, the current time by default;
# tests pass a fixed one. Demo sites are inactive, so a server started on demo.db by
# mistake never checks them
def build_demo( now: datetime | None = None ) -> DemoData:
    now     = now or utcnow()
    now     = now.replace( minute = now.minute - now.minute % 5, second = 0, microsecond = 0 )
    today   = now.replace( hour = 0, minute = 0 )
    start   = now - timedelta( days = DAYS )
    windows = _windows( today )
    rng     = random.Random( SEED )

    sites = [
        { "id": site.id, "url": site.url, "name": site.name, "is_active": False, "created_at": start }
        for site in SITES
    ]

    checks = []
    for site in SITES:
        own = [ w for w in windows if w.site_id == site.id ]
        at  = start
        while at <= now:
            kind = next( ( w.kind for w in own if w.start <= at < w.end ), "ok" )
            checks.append( { "site_id": site.id, "checked_at": at, **_outcome( kind, site.base_ms, rng ) } )
            at += INTERVAL

    return DemoData( sites = sites, checks = checks, notes = _notes( today ) )
