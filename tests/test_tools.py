""" AM 08/Dec/26
Tests for what get_checks_for_site (app/assistant/tools.py) reports about its own span:
covers and older_checks_exist. They let the agent say "I cannot see that far back"
instead of taking the last few checks for the whole history. No LLM: the tool is
called directly, the way LangChain calls it after the model asked for it.

Run: uv run pytest -v
"""

from datetime import timedelta

import pytest

from app.assistant.tools import make_tools
from app.models import CheckResult, Site, utcnow


# AM 08/Dec/26 - the tool by name, built around the test database
def _checks_tool( session_factory ):
    return { tool.name: tool for tool in make_tools( session_factory ) }[ "get_checks_for_site" ]


# AM 08/Dec/26 - one site with the given number of checks, one minute apart, the newest
# one a minute ago; returns the times, newest first
async def _site_with_checks( db, count: int ) -> list:
    db.add( Site( id = 1, url = "https://example.com", name = "example" ) )
    now   = utcnow()
    times = [ now - timedelta( minutes = minute ) for minute in range( 1, count + 1 ) ]
    for moment in times:
        db.add( CheckResult( site_id = 1, checked_at = moment, is_up = True, status_code = 200,
                             response_time_ms = 100.0, error = None ) )
    await db.commit()
    return times


# AM 08/Dec/26 - more checks in the database than asked: older_checks_exist is true, and
# covers spans exactly the returned checks, from the oldest returned to the newest
@pytest.mark.asyncio
async def test_checks_report_older_history( session_factory, db ):
    times  = await _site_with_checks( db, 5 )
    result = await _checks_tool( session_factory ).ainvoke( { "site_id": 1, "limit": 3 } )

    assert len( result[ "checks" ] ) == 3
    assert result[ "older_checks_exist" ] is True
    assert result[ "covers" ][ "to" ] == result[ "checks" ][ 0 ][ "checked_at" ]
    assert result[ "covers" ][ "from" ] == result[ "checks" ][ -1 ][ "checked_at" ]
    assert result[ "covers" ][ "from" ].startswith( times[ 2 ].strftime( "%Y-%m-%dT%H:%M" ) )


# AM 08/Dec/26 - exactly as many checks as asked: the extra row is not there, so nothing
# older exists, and the extra row is never shown to the model
@pytest.mark.asyncio
async def test_checks_whole_history_fits( session_factory, db ):
    await _site_with_checks( db, 3 )
    result = await _checks_tool( session_factory ).ainvoke( { "site_id": 1, "limit": 3 } )

    assert len( result[ "checks" ] ) == 3
    assert result[ "older_checks_exist" ] is False


# AM 08/Dec/26 - a site with no checks yet: no span to report, nothing older
@pytest.mark.asyncio
async def test_checks_empty_history( session_factory, db ):
    await _site_with_checks( db, 0 )
    result = await _checks_tool( session_factory ).ainvoke( { "site_id": 1 } )

    assert result[ "checks" ] == []
    assert result[ "covers" ] is None
    assert result[ "older_checks_exist" ] is False
