""" AM 07/Dec/26
Tests for the demo data (app/demo.py): the checks contain exactly the planned incidents,
and every note matches the checks it describes. Pure data, no database and no Chroma,
except the last test, which runs the whole seeding into a temporary folder.

Run: uv run pytest -v
"""

import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from app import installation
from app.demo import DAYS, INTERVAL, SITES, build_demo

# AM 07/Dec/26 - a fixed moment, not a round one: build_demo floors it to 06:10
NOW  = datetime( 2026, 12, 7, 6, 12, tzinfo = timezone.utc )
DATA = build_demo( NOW )

SHOP, API, BLOG, APP, DOCS = 1, 2, 3, 4, 5


# AM 07/Dec/26 - the checks of one site that were not a normal fast success
def _incident_checks( site_id: int ) -> list[ dict ]:
    return [
        check for check in DATA.checks
        if check[ "site_id" ] == site_id
        and ( check[ "error" ] is not None or check[ "response_time_ms" ] > 3000 )
    ]


# AM 07/Dec/26 - five sites, all inactive: a server started on demo.db must not check them
def test_sites_are_inactive():
    assert len( DATA.sites ) == len( SITES ) == 5
    assert not any( site[ "is_active" ] for site in DATA.sites )


# AM 07/Dec/26 - every site has a check every 5 minutes over 60 days, the last one at
# the floored current time, none in the future
def test_check_timeline():
    last  = NOW.replace( minute = 10 )
    first = last - timedelta( days = DAYS )
    per_site = Counter( check[ "site_id" ] for check in DATA.checks )

    assert set( per_site.values() ) == { DAYS * 24 * 12 + 1 }
    assert min( check[ "checked_at" ] for check in DATA.checks ) == first
    assert max( check[ "checked_at" ] for check in DATA.checks ) == last
    assert all( ( check[ "checked_at" ] - first ) % INTERVAL == timedelta( 0 ) for check in DATA.checks )


# AM 07/Dec/26 - exactly the planned failures, site by site
def test_failures_per_site():
    failures = Counter( ( check[ "site_id" ], check[ "error" ] ) for check in DATA.checks if not check[ "is_up" ] )
    assert failures == {
        ( SHOP, "timeout" ):       18,   # AM 07/Dec/26 - 6 nights x 3 checks
        ( API,  "connect_error" ): 36,   # AM 07/Dec/26 - 3 hours
        ( BLOG, "connect_error" ): 24,   # AM 07/Dec/26 - 2 hours
        ( APP,  "http_502" ):      4,    # AM 07/Dec/26 - 20 minutes
    }


# AM 07/Dec/26 - failed checks carry what the real checker would store: no response for
# timeouts and connection errors, a status and a time for the 502
def test_failure_fields_match_checker():
    for check in DATA.checks:
        if check[ "error" ] in ( "timeout", "connect_error" ):
            assert check[ "status_code" ] is None and check[ "response_time_ms" ] is None
        elif check[ "error" ] == "http_502":
            assert check[ "status_code" ] == 502 and check[ "response_time_ms" ] is not None
        else:
            assert check[ "is_up" ] and check[ "status_code" ] == 200


# AM 07/Dec/26 - shop fails at the same time of night in two separate episodes: the
# recurring incident the assistant has to connect to the old note
def test_shop_timeouts_recur_at_night():
    times = [ check[ "checked_at" ] for check in _incident_checks( SHOP ) ]
    days  = sorted( { moment.date() for moment in times } )

    assert { ( moment.hour, moment.minute ) for moment in times } == { ( 3, 0 ), ( 3, 5 ), ( 3, 10 ) }
    assert len( days ) == 6
    assert ( days[ 3 ] - days[ 2 ] ).days > 30


# AM 07/Dec/26 - docs is slow but never down: two days of 3.5-4.8 s answers, below the
# 5 s request timeout
def test_docs_slow_but_up():
    slow = _incident_checks( DOCS )
    assert len( slow ) == 2 * 6 * 12
    assert all( check[ "is_up" ] and 3500 <= check[ "response_time_ms" ] <= 4800 for check in slow )
    assert len( { check[ "checked_at" ].date() for check in slow } ) == 2


# AM 07/Dec/26 - the same moment gives the same data: response times come from a seeded RNG
def test_build_is_reproducible():
    assert build_demo( NOW ) == DATA


# AM 07/Dec/26 - four notes with unique ids, none for app: its 502 is the fresh case
# nobody has written up yet
def test_notes_cover_all_but_app():
    ids = [ note[ "id" ] for note in DATA.notes ]
    assert len( ids ) == len( set( ids ) ) == 4
    assert sorted( note[ "site_id" ] for note in DATA.notes ) == [ SHOP, API, BLOG, DOCS ]


# AM 07/Dec/26 - each note is consistent with the checks: its first and last day are
# days with incident checks of its site, and the text names the same dates as the metadata
@pytest.mark.parametrize( "note", DATA.notes, ids = lambda note: note[ "id" ] )
def test_note_matches_checks( note ):
    incident_days = { check[ "checked_at" ].date().isoformat() for check in _incident_checks( note[ "site_id" ] ) }

    assert note[ "date_from" ] in incident_days
    assert note[ "date_to" ] in incident_days
    assert note[ "date_from" ] <= note[ "date_to" ]
    assert note[ "date_from" ] in note[ "text" ]
    assert note[ "date_to" ] in note[ "text" ]


# AM 07/Dec/26 - shop's note describes only the first episode: last week's repeat is in
# the checks and nowhere in the notes
def test_shop_note_is_about_first_episode_only():
    note      = next( note for note in DATA.notes if note[ "site_id" ] == SHOP )
    last_week = max( check[ "checked_at" ] for check in _incident_checks( SHOP ) ).date().isoformat()
    assert note[ "date_to" ] < last_week
    assert last_week not in note[ "text" ]


# AM 07/Dec/26 - notes are plain English: the embedding model is English-only
def test_notes_are_ascii():
    assert all( note[ "text" ].isascii() for note in DATA.notes )


# AM 07/Dec/26 - the whole seeding, with the demo paths pointed at a temporary folder:
# tables and rows in the database, the notes in Chroma
@pytest.mark.asyncio
async def test_seed_demo_writes_database_and_notes( monkeypatch, tmp_path ):
    db_path = tmp_path / "demo.db"
    monkeypatch.setattr( installation, "DEMO_DB_PATH",        db_path )
    monkeypatch.setattr( installation, "DEMO_DATABASE_URL",   f"sqlite+aiosqlite:///{db_path.as_posix()}" )
    monkeypatch.setattr( installation, "DEMO_INCIDENTS_PATH", tmp_path / "demo-incidents" )

    assert await installation.seed_demo() == 0

    connection = sqlite3.connect( db_path )
    try:
        sites  = connection.execute( "SELECT COUNT(*), SUM(is_active) FROM sites" ).fetchone()
        checks = connection.execute( "SELECT COUNT(*) FROM check_results" ).fetchone()[ 0 ]
    finally:
        connection.close()
    assert sites == ( 5, 0 )
    assert checks == 5 * ( DAYS * 24 * 12 + 1 )

    store = installation.IncidentStore( tmp_path / "demo-incidents" )
    assert store.count() == 4
