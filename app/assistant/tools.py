"""Tools the assistant may call: thin wrappers over crud.

Every tool opens its own short session, returns plain JSON-ready data in the same
shape as the REST API (the same Pydantic schemas build it), and reports an
unknown site as data, not as an exception: the model reads the error and can
answer "no such site" instead of the whole run crashing.
"""

import asyncio
from dataclasses import asdict
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import crud
from app.assistant.incidents import IncidentStore, IncidentStoreMissing
from app.schemas import CheckRead, SiteStatusRead, StatsRead


# AM 01/Dec/26 - argument schemas. The model sees the descriptions and the bounds
# as JSON Schema, and LangChain validates the arguments against them before the
# coroutine runs, so an out-of-range value never reaches the database.
class StatsArgs( BaseModel ):
    site_id: int = Field( description = "Numeric site id. Call list_sites first if you only know a name or URL." )
    hours:   int = Field( 24, ge = 1, le = 720, description = "Window length in hours, 1-720. 7 days = 168." )


class ChecksArgs( BaseModel ):
    site_id: int = Field( description = "Numeric site id. Call list_sites first if you only know a name or URL." )
    # AM 01/Dec/26 - capped at 50, lower than the API's 500: every row lands in the
    # prompt, and a long list costs tokens without making the answer better
    limit:   int = Field( 10, ge = 1, le = 50, description = "How many recent checks, newest first, 1-50." )


# AM 05/Dec/26 - "in English" is said here, where the model reads it at the moment it
# writes the query: the embedding model behind the search knows English only, and a
# Russian query matches every note about equally badly
class IncidentsArgs( BaseModel ):
    query:   str        = Field(
        min_length  = 3,
        description = "What happened, in English, in a few words: 'timeouts at night', "
                      "'TLS certificate expired', 'slow responses'. Always translate the "
                      "user's words into English: the search understands English only.",
    )
    site_id: int | None = Field(
        None,
        description = "Only incidents of this site. Omit to search all sites.",
    )


# AM 01/Dec/26 - the error the model sees for a site id that does not exist
def _no_site( site_id: int ) -> dict[ str, str ]:
    return { "error": f"No site with id {site_id}. Call list_sites to see the existing ids." }


# AM 01/Dec/26 - builds the tools around a session factory, so the app passes the
# real database and tests or scripts pass an in-memory one (dependency injection)
# AM 05/Dec/26 - the same for the incident notes: INCIDENTS_PATH by default, a
# temporary store in tests and the demo
def make_tools(
    session_factory: async_sessionmaker[ AsyncSession ],
    incident_store:  IncidentStore | None = None,
) -> list[ StructuredTool ]:
    store = incident_store or IncidentStore()

    # AM 01/Dec/26 - all sites with their latest check: how the model maps a name to an id
    async def list_sites() -> list[ dict[ str, Any ] ]:
        async with session_factory() as session:
            rows = await crud.list_sites_with_last_check( session )
        items = []
        for site, check in rows:
            item = SiteStatusRead.model_validate( site )
            if check is not None:
                item.last_check = CheckRead.model_validate( check )
            # AM 01/Dec/26 - mode="json" turns datetimes into ISO strings; without it
            # LangChain falls back to str() and the model gets Python reprs
            items.append( item.model_dump( mode = "json" ) )
        return items

    # AM 01/Dec/26 - aggregated uptime over a window, the same numbers as GET /sites/{id}/stats
    async def get_stats_for_site( site_id: int, hours: int = 24 ) -> dict[ str, Any ]:
        async with session_factory() as session:
            if await crud.get_site( session, site_id ) is None:
                return _no_site( site_id )
            stats = await crud.get_stats_for_site( session, site_id = site_id, hours = hours )
        return StatsRead.model_validate( stats ).model_dump( mode = "json" )

    # AM 01/Dec/26 - individual recent checks, the same rows as GET /sites/{id}/checks
    # AM 08/Dec/26 - plus what they cover: the time span and whether older checks exist.
    # Without it the model took the last 20 checks (100 minutes) for the whole history
    # and answered "no site was down for 3 hours" with confidence (this is wrong).
    async def get_checks_for_site( site_id: int, limit: int = 10 ) -> dict[ str, Any ]:
        async with session_factory() as session:
            if await crud.get_site( session, site_id ) is None:
                return _no_site( site_id )
            # AM 08/Dec/26 - one row more than asked: if it comes back, older checks exist
            checks = await crud.get_checks_for_site( session, site_id = site_id, limit = limit + 1 )
        rows = [ CheckRead.model_validate( check ).model_dump( mode = "json" ) for check in checks[ :limit ] ]
        return {
            "site_id":            site_id,
            "checks":             rows,
            "covers":             { "from": rows[ -1 ][ "checked_at" ], "to": rows[ 0 ][ "checked_at" ] } if rows else None,
            "older_checks_exist": len( checks ) > limit,
        }

    # AM 05/Dec/26 - notes on past incidents closest in meaning to the query. An empty
    # list is an answer too: nothing similar happened, as far as the notes know
    async def search_past_incidents( query: str, site_id: int | None = None ) -> dict[ str, Any ]:
        if site_id is not None:
            async with session_factory() as session:
                if await crud.get_site( session, site_id ) is None:
                    return _no_site( site_id )
        # AM 05/Dec/26 - Chroma is synchronous and embedding the query takes CPU time,
        # so it runs in a worker thread and the event loop stays free
        try:
            notes = await asyncio.to_thread( store.search, query, site_id )
        except IncidentStoreMissing:
            return { "error": "No notes on past incidents are set up, so they cannot be searched." }
        return { "query": query, "incidents": [ asdict( note ) for note in notes ] }

    # AM 01/Dec/26 - StructuredTool.from_function(coroutine=...), not @tool on a sync
    # function: crud is async, and a sync wrapper would block the event loop that also
    # serves HTTP requests and runs the scheduler
    return [
        StructuredTool.from_function(
            coroutine   = list_sites,
            name        = "list_sites",
            description = "List all monitored sites with id, url, name, and the most recent "
                          "check (last_check is null if the site was never checked). Use it to "
                          "find a site id by name or URL, or to see which sites are down right now.",
        ),
        StructuredTool.from_function(
            coroutine   = get_stats_for_site,
            name        = "get_stats_for_site",
            description = "Uptime percent, average response time, total and failed checks of one "
                          "site over the last N hours. uptime_percent is null when the window "
                          "holds no checks, which means 'no data', not 'down'.",
            args_schema = StatsArgs,
        ),
        StructuredTool.from_function(
            coroutine   = get_checks_for_site,
            name        = "get_checks_for_site",
            description = "Recent individual checks of one site, newest first: time (UTC), "
                          "up or down, HTTP status code, response time, error tag "
                          "(timeout, connect_error, request_error, http_5xx). covers is the "
                          "time span of the returned checks; older_checks_exist = true means "
                          "there is earlier history that this result does not show.",
            args_schema = ChecksArgs,
        ),
        StructuredTool.from_function(
            coroutine   = search_past_incidents,
            name        = "search_past_incidents",
            description = "Search notes on past incidents by meaning: what happened, when "
                          "(date_from, date_to), and the cause. Use it for 'has this happened "
                          "before?', 'is this a recurring problem?', 'what caused it last "
                          "time?'. distance: smaller is closer. An empty list means no "
                          "similar incident was recorded.",
            args_schema = IncidentsArgs,
        ),
    ]
