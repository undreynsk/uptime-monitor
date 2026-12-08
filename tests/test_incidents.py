""" AM 07/Dec/26
Tests for the store of incident notes (app/assistant/incidents.py) and the tool over
it, search_past_incidents (app/assistant/tools.py). No LLM: the tool is called directly,
the way LangChain calls it after the model asked for it.

The notes are the demo notes (app/demo.py): MAX_DISTANCE was tuned on them, and they
are what the assistant searches in the demo. Every store lives in a temporary folder.
Chroma's embedding model is downloaded once, on the first run, into ~/.cache/chroma.

Run: uv run pytest -v
"""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.assistant.incidents import MAX_DISTANCE, IncidentNote, IncidentStore, IncidentStoreMissing
from app.assistant.tools import make_tools
from app.demo import build_demo
from app.models import Site

# AM 07/Dec/26 - a fixed moment, so the note dates are the same on every run
NOW   = datetime( 2026, 12, 7, 6, 12, tzinfo = timezone.utc )
NOTES = build_demo( NOW ).notes

# AM 07/Dec/26 - the largest possible squared L2 distance between normalized vectors:
# passed as max_distance when a test is about filtering or order, not about the threshold
ANY_DISTANCE = 4.0


# AM 07/Dec/26 - the demo notes by site: shop 1, api 2, blog 3, docs 5 (app 4 has none)
def _note_id( site_id: int ) -> str:
    return next( note[ "id" ] for note in NOTES if note[ "site_id" ] == site_id )


@pytest.fixture( scope = "module" )
def store( tmp_path_factory ) -> IncidentStore:
    """One store with the four demo notes for the whole module: embedding is the slow part."""
    store = IncidentStore( tmp_path_factory.mktemp( "incidents" ) )
    for note in NOTES:
        store.add( IncidentNote( **note ) )
    return store


# AM 07/Dec/26 - the tool by name, built around the test database and the given store
def _search_tool( session_factory, store: IncidentStore ):
    return { tool.name: tool for tool in make_tools( session_factory, store ) }[ "search_past_incidents" ]


# ---------------------------------------------------------------- IncidentStore


# AM 07/Dec/26 - searching a store that was never created is a loud error, and the
# search does not quietly create an empty folder on the way
def test_search_missing_store_raises( tmp_path ):
    path = tmp_path / "no-such-store"
    with pytest.raises( IncidentStoreMissing ):
        IncidentStore( path ).search( "timeouts at night" )
    assert not path.exists()


# AM 07/Dec/26 - count() of a store that does not exist is 0, and creates nothing either
def test_count_missing_store_is_zero( tmp_path ):
    path = tmp_path / "no-such-store"
    assert IncidentStore( path ).count() == 0
    assert not path.exists()


# AM 07/Dec/26 - an existing but empty store answers with an empty list, not an error:
# Chroma is asked for 3 results while it holds 0
def test_search_empty_store_returns_empty_list( tmp_path ):
    assert IncidentStore( tmp_path ).search( "timeouts at night" ) == []


# AM 07/Dec/26 - add() with an existing id replaces the note, so seeding twice gives no doubles
def test_add_same_id_replaces_note( tmp_path ):
    store = IncidentStore( tmp_path )
    note  = IncidentNote( **NOTES[ 0 ] )
    store.add( note )
    note.text = "shop: the backup again, rewritten note."
    store.add( note )

    assert store.count() == 1
    found = store.search( "backup", max_distance = ANY_DISTANCE )
    assert found[ 0 ].text == note.text


# AM 07/Dec/26 - search by meaning: each query shares few or no words with its note,
# and the right note still comes first and passes the distance threshold
@pytest.mark.parametrize( "query, site_id", [
    ( "timeouts at night",            1 ),
    ( "certificate problem",          2 ),
    ( "domain name does not resolve", 3 ),
    ( "slow responses",               5 ),
] )
def test_search_finds_note_by_meaning( store, query, site_id ):
    found = store.search( query )
    assert found, f"nothing found for {query!r}"
    assert found[ 0 ].id == _note_id( site_id )
    assert found[ 0 ].distance <= MAX_DISTANCE


# AM 07/Dec/26 - every field comes back from Chroma as it was written, plus the distance
def test_search_returns_all_fields( store ):
    found    = store.search( "certificate problem", site_id = 2 )
    expected = next( note for note in NOTES if note[ "site_id" ] == 2 )

    assert len( found ) == 1
    note = found[ 0 ]
    assert ( note.id, note.text, note.site_id, note.tag ) == \
           ( expected[ "id" ], expected[ "text" ], 2, "tls" )
    assert ( note.date_from, note.date_to, note.source ) == \
           ( expected[ "date_from" ], expected[ "date_to" ], "seed" )
    assert isinstance( note.distance, float )


# AM 07/Dec/26 - site_id filters before ranking: the shop note is the best match for
# night timeouts, yet a search limited to api never returns it
def test_search_site_filter( store ):
    found = store.search( "timeouts at night", site_id = 2, max_distance = ANY_DISTANCE )
    assert found
    assert all( note.site_id == 2 for note in found )


# AM 07/Dec/26 - a query about nothing in the notes returns nothing: the threshold drops
# the nearest notes instead of handing them to the agent as an answer
def test_search_unrelated_query_returns_nothing( store ):
    assert store.search( "chocolate cake recipe" ) == []


# AM 07/Dec/26 - results are ordered closest first and capped by limit; a limit above
# the number of notes is fine
def test_search_limit_and_order( store ):
    two = store.search( "website problem", limit = 2, max_distance = ANY_DISTANCE )
    assert len( two ) == 2
    assert two[ 0 ].distance <= two[ 1 ].distance

    everything = store.search( "website problem", limit = 10, max_distance = ANY_DISTANCE )
    assert len( everything ) == len( NOTES )


# AM 07/Dec/26 - notes written later by the agent will carry extra metadata; reading a
# note must ignore fields it does not know instead of failing
def test_search_ignores_unknown_metadata( tmp_path ):
    store = IncidentStore( tmp_path )
    store.add( IncidentNote( **NOTES[ 0 ] ) )
    collection = store._open( create = False )
    collection.update(
        ids       = [ NOTES[ 0 ][ "id" ] ],
        metadatas = [ { **collection.get( ids = [ NOTES[ 0 ][ "id" ] ] )[ "metadatas" ][ 0 ],
                        "status": "confirmed", "occurrences": 2 } ],
    )

    found = store.search( "timeouts at night" )
    assert found[ 0 ].id == NOTES[ 0 ][ "id" ]


# ---------------------------------------------------------------- search_past_incidents tool


# AM 07/Dec/26 - the tool answers with the query and the found notes as plain dicts
@pytest.mark.asyncio
async def test_tool_returns_notes( session_factory, db, store ):
    db.add( Site( id = 2, url = "https://api.example.com", name = "api" ) )
    await db.commit()

    result = await _search_tool( session_factory, store ).ainvoke(
        { "query": "certificate problem", "site_id": 2 }
    )

    assert result[ "query" ] == "certificate problem"
    assert [ note[ "id" ] for note in result[ "incidents" ] ] == [ _note_id( 2 ) ]
    assert result[ "incidents" ][ 0 ][ "site_id" ] == 2


# AM 07/Dec/26 - without site_id the tool searches all sites and needs no site in the database
@pytest.mark.asyncio
async def test_tool_without_site_searches_all( session_factory, store ):
    result = await _search_tool( session_factory, store ).ainvoke( { "query": "timeouts at night" } )
    assert result[ "incidents" ][ 0 ][ "id" ] == _note_id( 1 )


# AM 07/Dec/26 - an unknown site is reported as data the model can read, like the other tools
@pytest.mark.asyncio
async def test_tool_unknown_site_is_error( session_factory, store ):
    result = await _search_tool( session_factory, store ).ainvoke(
        { "query": "timeouts at night", "site_id": 999 }
    )
    assert "No site with id 999" in result[ "error" ]


# AM 07/Dec/26 - a missing store is reported as data too, not as an exception that
# would end the whole question
@pytest.mark.asyncio
async def test_tool_missing_store_is_error( session_factory, tmp_path ):
    missing = IncidentStore( tmp_path / "no-such-store" )
    result  = await _search_tool( session_factory, missing ).ainvoke( { "query": "timeouts at night" } )
    assert "No notes on past incidents" in result[ "error" ]


# AM 07/Dec/26 - IncidentsArgs rejects a query shorter than 3 characters before the
# search runs
@pytest.mark.asyncio
async def test_tool_rejects_short_query( session_factory, store ):
    with pytest.raises( ValidationError ):
        await _search_tool( session_factory, store ).ainvoke( { "query": "ab" } )
