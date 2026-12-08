""" AM 03/Dec/26
Command-line front end of the LLM assistant: ask questions about the monitoring
data in monitor.db and see which tools the agent called on the way to the answer.

One question:   uv run python scripts/ask.py "Which sites are down right now?"
Several:        uv run python scripts/ask.py      (empty line or "exit" to quit)
Demo data:      uv run python scripts/ask.py --demo [question]
                (made by 'uv run python -m app.installation --demo')

Works from any folder: the script switches to the project root itself.
Every question costs 2-4 requests of the free Groq quota.
Every question, its tool calls, the answer, the time and any failure go to ask.log
in the project root.
"""

import asyncio
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path( __file__ ).resolve().parent.parent

# AM 08/Dec/26 - a log of its own for this script, so a failure can be read after the
# terminal is closed and a slow answer can be traced to its tool calls. A named logger,
# not basicConfig: the root logger would also collect the INFO chatter of httpx and
# LangChain. Appends, never rotates: one line per event, a few per question
LOG_FILE = ROOT / "ask.log"
log      = logging.getLogger( "ask" )
handler  = logging.FileHandler( LOG_FILE, encoding = "utf-8" )
handler.setFormatter( logging.Formatter( "%(asctime)s %(levelname)s %(message)s" ) )
log.addHandler( handler )
log.setLevel( logging.INFO )
log.propagate = False

# AM 07/Dec/26 - piped or redirected output on Windows is encoded in the ANSI code page
# (cp1251), which lacks characters the model writes, such as "almost equal" and
# "greater or equal" signs: printing the answer crashed with UnicodeEncodeError
sys.stdout.reconfigure( encoding = "utf-8" )

# AM 03/Dec/26 - makes "app" importable when the script is started by its path
sys.path.insert( 0, str( ROOT ) )

# AM 05/Dec/26 - the default DATABASE_URL is relative to the current folder; started
# from scripts/ the script would look for scripts/monitor.db. Done before importing
# app, because app.database builds the engine at import time
os.chdir( ROOT )

# AM 07/Dec/26 - --demo points the assistant at the demo data through the same two
# settings, set before app.config reads them at import. app.demo is safe to import this
# early: it does not import app.config
from app.demo import DEMO_DATABASE_URL, DEMO_DB_PATH, DEMO_INCIDENTS_PATH  # noqa: E402

DEMO = "--demo" in sys.argv[ 1: ]
if DEMO:
    sys.argv.remove( "--demo" )
    if not DEMO_DB_PATH.exists():
        sys.exit( "Demo data not found. Create it first: uv run python -m app.installation --demo" )
    os.environ[ "DATABASE_URL" ]   = DEMO_DATABASE_URL
    os.environ[ "INCIDENTS_PATH" ] = str( DEMO_INCIDENTS_PATH )

import groq                                                      # noqa: E402
from langgraph.errors import GraphRecursionError                  # noqa: E402

from app.assistant.agent import MAX_STEPS, AssistantNotConfigured, ask, build_model  # noqa: E402
from app.database import engine, ensure_db_exists                 # noqa: E402

# AM 03/Dec/26 - the failures a user can actually run into, each with a message that
# says what to do; anything else is a bug, and its traceback goes to ask.log. Looked up with
# isinstance, like except does, so order matters: APITimeoutError is a subclass of
# APIConnectionError and has to come first, or a timeout reads as "no network"
KNOWN_ERRORS = {
    groq.RateLimitError:     "Groq rate limit reached (429): the free quota is spent for now, try later.",
    groq.APITimeoutError:    "Groq did not answer in time. Try again.",
    groq.APIConnectionError: "Cannot reach Groq: check the network connection.",
    GraphRecursionError:     f"The agent did not finish in {MAX_STEPS} steps, so it was stopped. "
                             "Try a simpler question.",
}

# AM 08/Dec/26 - Groq's 413: ONE request to the model is larger than the free tier's
# tokens-per-minute limit, because the tool results piled up in the conversation (a
# question over the history of several sites pulls hundreds of checks). Unlike 429 it
# is not temporary: the same question fails again. The SDK has no class for 413, it
# comes as the general APIStatusError, so it is matched by its status code
TOO_LARGE = ( "The question needs more data than Groq's free tier takes in one request. "
              "Ask about one site or a shorter period." )


# AM 08/Dec/26 - the message for a failure the user can act on, None for anything else
def known_message( error: Exception ) -> str | None:
    if isinstance( error, groq.APIStatusError ) and error.status_code == 413:
        return TOO_LARGE
    return next( ( text for kind, text in KNOWN_ERRORS.items() if isinstance( error, kind ) ), None )

# AM 03/Dec/26 - typographic characters the model puts in despite the prompt: they
# look like plain ones in a terminal but break copying a date or searching for it
PLAIN_CHARS = str.maketrans( {
    "\u2010": "-",      # hyphen
    "\u2011": "-",      # non-breaking hyphen, used in dates: 2026-11-30
    "\u2012": "-",      # figure dash
    "\u2013": "-",      # en dash
    "\u2014": "-",      # em dash
    "\u00a0": " ",      # no-break space
    "\u202f": " ",      # narrow no-break space: "~ 950 ms"
} )


# AM 03/Dec/26 - plain ASCII-ish text for the terminal: typographic characters replaced,
# trailing spaces cut (two of them are a Markdown line break, invisible but copied along)
def to_plain( text: str ) -> str:
    lines = text.translate( PLAIN_CHARS ).splitlines()
    return "\n".join( line.rstrip() for line in lines ).strip()


# AM 03/Dec/26 - asks one question and prints the tool calls, the answer and the time;
# a known failure is printed as one line and the session goes on
# AM 08/Dec/26 - the same goes to ask.log; an unexpected failure is one line here and
# a full traceback there, and the session goes on as well
async def answer( question: str ) -> None:
    started = time.monotonic()
    log.info( "question%s: %s", " (demo)" if DEMO else "", question )
    try:
        result = await ask( question )
    except Exception as error:
        message = known_message( error )
        if message is None:
            log.exception( "unexpected failure after %.1fs", time.monotonic() - started )
            print( f"  error: unexpected failure, the traceback is in {LOG_FILE}" )
        else:
            log.warning( "failed after %.1fs: %r", time.monotonic() - started, error )
            print( f"  error: {message}" )
        return

    elapsed = time.monotonic() - started
    for call in result.tool_calls:
        args = ", ".join( f"{name}={value}" for name, value in call.args.items() )
        log.info( "tool: %s(%s)", call.name, args )
        print( f"  -> {call.name}({args})" )
    text = to_plain( result.answer )
    log.info( "answer in %.1fs, %s: %s", elapsed, result.model, text.replace( "\n", " " ) )
    print()
    print( text )
    print( f"\n  [{result.model}, {elapsed:.1f}s]" )


# AM 03/Dec/26 - one question from the arguments, or an interactive loop without them
async def main() -> None:
    # AM 03/Dec/26 - both checks up front, so a missing key or a missing database is
    # one clear line before anything is asked, not an error on every question
    try:
        build_model()
        ensure_db_exists()
    except ( AssistantNotConfigured, RuntimeError ) as error:
        log.error( "not started: %s", error )
        sys.exit( str( error ) )

    try:
        if len( sys.argv ) > 1:
            await answer( " ".join( sys.argv[ 1: ] ) )
            return

        print( f"Ask about the monitored sites{' (demo data)' if DEMO else ''}. Empty line or 'exit' to quit." )
        while True:
            # AM 03/Dec/26 - input() blocks, so it runs in a thread and the event loop stays free
            question = ( await asyncio.to_thread( input, "\n? " ) ).strip()
            if question.lower() in ( "", "exit", "quit" ):
                break
            await answer( question )
    except ( KeyboardInterrupt, EOFError ):
        print()
    finally:
        # AM 03/Dec/26 - close the database connections while the loop is still alive,
        # otherwise aiosqlite complains about a closed event loop at exit
        await engine.dispose()


asyncio.run( main() )
