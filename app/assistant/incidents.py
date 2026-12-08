"""Store of notes on past incidents, searched by meaning: the retrieval part of a small RAG.

A note is a short English text about one incident of one site: what happened, when,
and why. search() returns the notes closest in meaning to a query, so "certificate
problem" finds "TLS certificate expired" without sharing a single word with it.

Notes and queries are in English on purpose. Chroma's built-in embedding model
(all-MiniLM-L6-v2, run through ONNX, no torch) is English-only: a Russian query
lands next to everything at once. The user still asks in any language - the agent
writes the search query in English itself (said in the tool description).

This module knows Chroma and nothing about the LLM, the same split as crud and the
tools over it. Chroma's API is synchronous; async callers go through asyncio.to_thread.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import settings

# AM 05/Dec/26 - one collection for all notes; the site is a metadata field to filter on
COLLECTION = "incidents"

# AM 05/Dec/26 - hits farther than this are dropped. A vector search always returns the
# nearest notes, even when none is about the query, and the agent would build an answer
# on them. Measured on sample notes: relevant hits 1.0-1.17, unrelated ones 1.6-1.9.
# To be tuned on the demo notes
MAX_DISTANCE = 1.4


# AM 05/Dec/26 - one note. distance is filled in by search() only: smaller means closer.
# The collection uses Chroma's default metric, squared L2; on the normalized vectors of
# this model it ranks exactly like cosine distance (0 = same meaning, 2 = opposite)
@dataclass
class IncidentNote:
    id:        str
    text:      str
    site_id:   int
    date_from: str                   # AM 05/Dec/26 - ISO date, "2026-11-20"
    date_to:   str
    tag:       str                   # AM 05/Dec/26 - timeout, dns, tls, http_5xx, slow, refused
    source:    str = "seed"          # AM 05/Dec/26 - "seed" written by hand; "agent" later, by save_incident_note
    distance:  float | None = None


class IncidentStoreMissing( RuntimeError ):
    """The store folder does not exist, so there is nothing to search."""


# AM 05/Dec/26 - the notes of one store folder. The Chroma client is opened lazily, on the
# first add or search, so importing the module or building the tools costs nothing
class IncidentStore:

    # AM 05/Dec/26 - path defaults to INCIDENTS_PATH; tests pass a temporary folder
    def __init__( self, path: str | Path | None = None ):
        self.path        = Path( path or settings.incidents_path )
        self._collection = None

    # AM 05/Dec/26 - opens the collection. Searching never creates the store: like the
    # database, it is made only by the setup step that writes notes, so a wrong
    # INCIDENTS_PATH fails loudly instead of quietly answering "no past incidents"
    def _open( self, create: bool ):
        if self._collection is None:
            if not create and not self.path.exists():
                raise IncidentStoreMissing(
                    f"Incident store not found: {self.path.resolve()}. "
                    "Seed it first (see README, LLM assistant)."
                )
            # AM 05/Dec/26 - telemetry off: Chroma otherwise sends anonymous usage events
            client = chromadb.PersistentClient(
                path     = str( self.path ),
                settings = ChromaSettings( anonymized_telemetry = False ),
            )
            self._collection = client.get_or_create_collection( COLLECTION )
        return self._collection

    # AM 05/Dec/26 - writes a note, or replaces the one with the same id: seeding twice
    # leaves the same notes, not doubles. The text is embedded here, on write
    def add( self, note: IncidentNote ) -> None:
        self._open( create = True ).upsert(
            ids       = [ note.id ],
            documents = [ note.text ],
            metadatas = [ {
                "site_id":   note.site_id,
                "date_from": note.date_from,
                "date_to":   note.date_to,
                "tag":       note.tag,
                "source":    note.source,
            } ],
        )

    # AM 05/Dec/26 - number of notes in the store, 0 if the store does not exist yet
    def count( self ) -> int:
        if self._collection is None and not self.path.exists():
            return 0
        return self._open( create = True ).count()

    # AM 05/Dec/26 - the notes closest in meaning to the query, closest first, optionally
    # only those of one site, none farther than max_distance: an empty list means "no
    # similar incident". Raises IncidentStoreMissing if the store was never created
    def search(
        self,
        query:        str,
        site_id:      int | None = None,
        limit:        int        = 3,
        max_distance: float      = MAX_DISTANCE,
    ) -> list[ IncidentNote ]:

        result = self._open( create = False ).query(
            query_texts = [ query ],
            n_results   = limit,
            where       = { "site_id": site_id } if site_id is not None else None,
        )
        # AM 05/Dec/26 - query() takes a list of queries and answers with a list per
        # query; there is one query here, hence the [ 0 ] everywhere
        return [
            _to_note( note_id, text, meta, distance )
            for note_id, text, meta, distance in zip(
                result[ "ids" ][ 0 ], result[ "documents" ][ 0 ],
                result[ "metadatas" ][ 0 ], result[ "distances" ][ 0 ],
            )
            if distance <= max_distance
        ]


# AM 05/Dec/26 - one search hit as a note. Fields are copied by name, not with **meta:
# notes written by the agent later carry extra metadata (status, count) and must not break this
def _to_note( note_id: str, text: str, meta: dict[ str, Any ], distance: float ) -> IncidentNote:
    return IncidentNote(
        id        = note_id,
        text      = text,
        site_id   = int( meta[ "site_id" ] ),
        date_from = str( meta[ "date_from" ] ),
        date_to   = str( meta[ "date_to" ] ),
        tag       = str( meta[ "tag" ] ),
        source    = str( meta.get( "source", "seed" ) ),
        distance  = round( distance, 3 ),
    )
