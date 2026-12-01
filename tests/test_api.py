""" AM 28/Nov/26
Tests for the read endpoints: GET /sites/{id}/checks and GET /sites/{id}/stats
(added 28/Nov/26), GET /sites with the last check of every site (added 01/Dec/26).

Run: uv run pytest -v
"""

from datetime import timedelta

import pytest

from app.models import CheckResult, Site, utcnow


# AM 30/Nov/26 - arranges a site directly in the database, bypassing POST /sites:
# these tests check reading, so creation must not depend on another endpoint working
async def _make_site( db, url: str = "https://example.com/" ) -> Site:
    site = Site( url = url, name = "Example" )
    db.add( site )
    await db.commit()
    await db.refresh( site )
    return site


# AM 30/Nov/26 - plants check rows with explicit timestamps, so a test can place
# them inside or outside the window it is about to ask for
async def _add_checks( db, site_id: int, checks: list[ dict ] ) -> None:
    # AM 28/Nov/26 - checked_at is passed explicitly instead of letting the column
    # default fire, because the window tests need rows planted in the past
    for check in checks:
        db.add( CheckResult( site_id = site_id, **check ) )
    await db.commit()


# AM 28/Nov/26 - /checks on a site that does not exist: 404, not an empty list.
# "no such site" and "site with no data" must stay distinguishable
@pytest.mark.asyncio
async def test_checks_unknown_site_is_404( client ):
    response = await client.get( "/sites/999/checks" )
    assert response.status_code == 404


# AM 30/Nov/26 - the same rule for /stats: a missing site is 404, not zeroed stats
@pytest.mark.asyncio
async def test_stats_unknown_site_is_404( client ):
    response = await client.get( "/sites/999/stats" )
    assert response.status_code == 404


# AM 28/Nov/26 - a real site with no checks yet returns an empty list and HTTP 200
@pytest.mark.asyncio
async def test_checks_empty_history_returns_empty_list( client, db ):
    site = await _make_site( db )
    response = await client.get( f"/sites/{site.id}/checks" )
    assert response.status_code == 200
    assert response.json() == []


# AM 30/Nov/26 - the ORDER BY in crud.get_checks_for_site: newest check comes first,
# and every field survives the trip through CheckRead
@pytest.mark.asyncio
async def test_checks_newest_first( client, db ):
    site = await _make_site( db )
    now = utcnow()
    await _add_checks( db, site.id, [
        { "checked_at": now - timedelta( minutes = 10 ), "is_up": True,  "status_code": 200,
          "response_time_ms": 100.0, "error": None },
        { "checked_at": now - timedelta( minutes = 5 ),  "is_up": False, "status_code": None,
          "response_time_ms": None,  "error": "timeout" },
        { "checked_at": now,                             "is_up": True,  "status_code": 200,
          "response_time_ms": 120.0, "error": None },
    ] )

    body = ( await client.get( f"/sites/{site.id}/checks" ) ).json()

    assert len( body ) == 3
    assert [ item[ "checked_at" ] for item in body ] == sorted(
        ( item[ "checked_at" ] for item in body ), reverse = True
    )
    assert body[ 0 ][ "response_time_ms" ] == 120.0
    assert body[ 1 ][ "error" ] == "timeout"


# AM 30/Nov/26 - ?limit=N really reaches the SQL LIMIT: 10 rows stored, 3 returned
@pytest.mark.asyncio
async def test_checks_limit_is_applied( client, db ):
    site = await _make_site( db )
    now = utcnow()
    await _add_checks( db, site.id, [
        { "checked_at": now - timedelta( minutes = i ), "is_up": True, "status_code": 200,
          "response_time_ms": 100.0, "error": None }
        for i in range( 10 )
    ] )

    body = ( await client.get( f"/sites/{site.id}/checks?limit=3" ) ).json()
    assert len( body ) == 3


# AM 28/Nov/26 - the Query bounds must reject bad input before any SQL runs
@pytest.mark.asyncio
@pytest.mark.parametrize( "limit", [ 0, -1, 501 ] )
async def test_checks_limit_out_of_range_is_422( client, db, limit ):
    site = await _make_site( db )
    response = await client.get( f"/sites/{site.id}/checks?limit={limit}" )
    assert response.status_code == 422


# AM 28/Nov/26 - the division-by-zero case: uptime is None, never 0, so an
# unchecked site is not reported as a site that was down the whole time
@pytest.mark.asyncio
async def test_stats_empty_window_does_not_divide_by_zero( client, db ):
    site = await _make_site( db )

    body = ( await client.get( f"/sites/{site.id}/stats" ) ).json()

    assert body[ "checks_total" ]         == 0
    assert body[ "checks_failed" ]        == 0
    assert body[ "uptime_percent" ]       is None
    assert body[ "avg_response_time_ms" ] is None
    assert body[ "period_hours" ]         == 24


# AM 30/Nov/26 - the core arithmetic of crud.get_stats_for_site: uptime percentage
# and the average response time over a window with one failure in it
@pytest.mark.asyncio
async def test_stats_computes_uptime_and_average( client, db ):
    site = await _make_site( db )
    now = utcnow()
    # AM 28/Nov/26 - 3 up out of 4 = 75%; the failed check carries no timing, so
    # the average must come out as (100 + 200 + 300) / 3 and ignore it
    await _add_checks( db, site.id, [
        { "checked_at": now - timedelta( minutes = 4 ), "is_up": True,  "status_code": 200,
          "response_time_ms": 100.0, "error": None },
        { "checked_at": now - timedelta( minutes = 3 ), "is_up": True,  "status_code": 200,
          "response_time_ms": 200.0, "error": None },
        { "checked_at": now - timedelta( minutes = 2 ), "is_up": True,  "status_code": 404,
          "response_time_ms": 300.0, "error": None },
        { "checked_at": now - timedelta( minutes = 1 ), "is_up": False, "status_code": None,
          "response_time_ms": None,  "error": "timeout" },
    ] )

    body = ( await client.get( f"/sites/{site.id}/stats?hours=1" ) ).json()

    assert body[ "checks_total" ]         == 4
    assert body[ "checks_failed" ]        == 1
    assert body[ "uptime_percent" ]       == 75.0
    assert body[ "avg_response_time_ms" ] == 200.0
    assert body[ "period_hours" ]         == 1


# AM 28/Nov/26 - the window must actually cut: old rows stay in the table but
# must not reach the aggregate
@pytest.mark.asyncio
async def test_stats_window_excludes_older_checks( client, db ):
    site = await _make_site( db )
    now = utcnow()
    await _add_checks( db, site.id, [
        { "checked_at": now - timedelta( minutes = 30 ), "is_up": True,  "status_code": 200,
          "response_time_ms": 100.0, "error": None },
        { "checked_at": now - timedelta( hours = 48 ),   "is_up": False, "status_code": None,
          "response_time_ms": None,  "error": "timeout" },
    ] )

    body = ( await client.get( f"/sites/{site.id}/stats?hours=1" ) ).json()

    assert body[ "checks_total" ]   == 1
    assert body[ "checks_failed" ]  == 0
    assert body[ "uptime_percent" ] == 100.0


# AM 28/Nov/26 - history belongs to one site only
@pytest.mark.asyncio
async def test_stats_counts_only_the_requested_site( client, db ):
    first  = await _make_site( db, "https://first.example.com/" )
    second = await _make_site( db, "https://second.example.com/" )
    now = utcnow()
    await _add_checks( db, first.id, [
        { "checked_at": now, "is_up": True, "status_code": 200,
          "response_time_ms": 100.0, "error": None },
    ] )
    await _add_checks( db, second.id, [
        { "checked_at": now, "is_up": False, "status_code": None,
          "response_time_ms": None, "error": "timeout" },
        { "checked_at": now, "is_up": False, "status_code": None,
          "response_time_ms": None, "error": "timeout" },
    ] )

    body = ( await client.get( f"/sites/{second.id}/stats?hours=1" ) ).json()

    assert body[ "checks_total" ]   == 2
    assert body[ "checks_failed" ]  == 2
    assert body[ "uptime_percent" ] == 0.0


# AM 30/Nov/26 - the Query bounds on ?hours, mirror of the limit test above
@pytest.mark.asyncio
@pytest.mark.parametrize( "hours", [ 0, -1, 721 ] )
async def test_stats_hours_out_of_range_is_422( client, db, hours ):
    site = await _make_site( db )
    response = await client.get( f"/sites/{site.id}/stats?hours={hours}" )
    assert response.status_code == 422


# AM 01/Dec/26 - GET /sites with no sites at all: an empty list, not an error
@pytest.mark.asyncio
async def test_list_sites_empty( client ):
    response = await client.get( "/sites" )
    assert response.status_code == 200
    assert response.json() == []


# AM 01/Dec/26 - a site the scheduler has not reached yet is still listed, with
# last_check null: the LEFT JOIN must not drop it
@pytest.mark.asyncio
async def test_list_sites_without_checks_has_null_last_check( client, db ):
    site = await _make_site( db )

    body = ( await client.get( "/sites" ) ).json()

    assert len( body ) == 1
    assert body[ 0 ][ "id" ]         == site.id
    assert body[ 0 ][ "url" ]        == site.url
    assert body[ 0 ][ "last_check" ] is None


# AM 01/Dec/26 - last_check is the newest check by time, not the last row inserted:
# rows are planted out of order on purpose
@pytest.mark.asyncio
async def test_list_sites_last_check_is_newest( client, db ):
    site = await _make_site( db )
    now = utcnow()
    await _add_checks( db, site.id, [
        { "checked_at": now,                             "is_up": False, "status_code": 503,
          "response_time_ms": 80.0,  "error": "http_503" },
        { "checked_at": now - timedelta( minutes = 10 ), "is_up": True,  "status_code": 200,
          "response_time_ms": 100.0, "error": None },
    ] )

    last = ( await client.get( "/sites" ) ).json()[ 0 ][ "last_check" ]

    assert last[ "is_up" ]       is False
    assert last[ "status_code" ] == 503
    assert last[ "error" ]       == "http_503"


# AM 01/Dec/26 - each site gets its own last check, one row per site, in id order:
# no mixing between sites and no duplicates from the join
@pytest.mark.asyncio
async def test_list_sites_last_check_per_site( client, db ):
    first  = await _make_site( db, "https://first.example.com/" )
    second = await _make_site( db, "https://second.example.com/" )
    third  = await _make_site( db, "https://third.example.com/" )
    now = utcnow()
    await _add_checks( db, first.id, [
        { "checked_at": now - timedelta( minutes = 5 ), "is_up": False, "status_code": None,
          "response_time_ms": None,  "error": "timeout" },
        { "checked_at": now,                            "is_up": True,  "status_code": 200,
          "response_time_ms": 100.0, "error": None },
    ] )
    await _add_checks( db, second.id, [
        { "checked_at": now,                            "is_up": False, "status_code": None,
          "response_time_ms": None,  "error": "connect_error" },
    ] )

    body = ( await client.get( "/sites" ) ).json()

    assert [ item[ "id" ] for item in body ] == [ first.id, second.id, third.id ]
    assert body[ 0 ][ "last_check" ][ "is_up" ] is True
    assert body[ 1 ][ "last_check" ][ "error" ] == "connect_error"
    assert body[ 2 ][ "last_check" ] is None
