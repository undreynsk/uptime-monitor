""" AM 01/Dec/26
Tests for check_site: how every kind of server answer, and every kind of network
failure, turns into a CheckOutcome.

No real network: httpx.MockTransport hands the request to a local function that
plays the server. check_site receives the client from outside, so it cannot tell
the difference.

Run: uv run pytest -v
"""

from collections.abc import Callable

import httpx
import pytest

from app.monitor.checker import CheckOutcome, check_site

URL = "https://example.com/"


# AM 01/Dec/26 - runs check_site against a fake server: handler gets the request
# and either returns a response or raises, exactly like a real transport would
async def _check_with( handler: Callable[ [ httpx.Request ], httpx.Response ] ) -> CheckOutcome:
    transport = httpx.MockTransport( handler )
    async with httpx.AsyncClient( transport = transport ) as client:
        return await check_site( client, URL )


# AM 01/Dec/26 - builds a handler that always raises the given httpx error,
# which is how a transport reports "no response at all"
def _failing_with( error_class: type[ httpx.HTTPError ] ) -> Callable[ [ httpx.Request ], httpx.Response ]:
    # AM 01/Dec/26 - the fake server itself: never answers, only raises
    def handler( request: httpx.Request ) -> httpx.Response:
        raise error_class( "simulated failure", request = request )
    return handler


# AM 01/Dec/26 - 200 is the plain "up": status kept, time measured, no error
@pytest.mark.asyncio
async def test_200_is_up():
    outcome = await _check_with( lambda request: httpx.Response( 200 ) )

    assert outcome.is_up is True
    assert outcome.status_code == 200
    assert outcome.error is None
    assert outcome.response_time_ms is not None
    assert outcome.response_time_ms >= 0


# AM 01/Dec/26 - the project rule from the README: any 4xx means the server answered
# and works, the fault is on the client side, so the site counts as up
@pytest.mark.asyncio
@pytest.mark.parametrize( "status_code", [ 301, 403, 404, 429, 499 ] )
async def test_below_500_is_up( status_code ):
    outcome = await _check_with( lambda request: httpx.Response( status_code ) )

    assert outcome.is_up is True
    assert outcome.status_code == status_code
    assert outcome.error is None


# AM 01/Dec/26 - 5xx is the server failing itself: down, but the code and the time
# are still recorded, because an answer did arrive
@pytest.mark.asyncio
@pytest.mark.parametrize( "status_code", [ 500, 502, 503, 504 ] )
async def test_5xx_is_down_with_code( status_code ):
    outcome = await _check_with( lambda request: httpx.Response( status_code ) )

    assert outcome.is_up is False
    assert outcome.status_code == status_code
    assert outcome.error == f"http_{status_code}"
    assert outcome.response_time_ms is not None


# AM 01/Dec/26 - each family of network failure gets its own error tag, and none of
# them escapes check_site as an exception. ConnectTimeout is a subclass of both
# TimeoutException and TransportError: it must land on "timeout", which proves the
# except order in checker.py (most specific first)
@pytest.mark.asyncio
@pytest.mark.parametrize( "error_class, expected_tag", [
    ( httpx.ReadTimeout,          "timeout" ),
    ( httpx.ConnectTimeout,       "timeout" ),
    ( httpx.ConnectError,         "connect_error" ),
    ( httpx.RemoteProtocolError,  "request_error" ),
    ( httpx.TooManyRedirects,     "request_error" ),
] )
async def test_network_failure_is_down_without_response( error_class, expected_tag ):
    outcome = await _check_with( _failing_with( error_class ) )

    assert outcome == CheckOutcome(
        is_up            = False,
        status_code      = None,
        response_time_ms = None,
        error            = expected_tag,
    )


# AM 01/Dec/26 - check_site asks for exactly the URL it was given, with GET
@pytest.mark.asyncio
async def test_requests_the_given_url_with_get():
    seen: list[ httpx.Request ] = []

    # AM 01/Dec/26 - fake server that remembers what it was asked
    def handler( request: httpx.Request ) -> httpx.Response:
        seen.append( request )
        return httpx.Response( 200 )

    await _check_with( handler )

    assert len( seen ) == 1
    assert seen[ 0 ].method == "GET"
    assert str( seen[ 0 ].url ) == URL
