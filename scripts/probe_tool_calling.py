""" AM 01/Dec/26
Probes tool calling on the Groq chat models: does the model call the right tool
with the right arguments? Two questions per model - a simple one and one that
needs two tools. Never prints the key.
"""

import json
import sys
import time
from pathlib import Path

import httpx

# AM 01/Dec/26 - .env in the project root, resolved from this file: works from any clone and any cwd
ENV_FILE = Path( __file__ ).resolve().parent.parent / ".env"
API_URL  = "https://api.groq.com/openai/v1/chat/completions"
MODELS   = [ "openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b" ]

# AM 01/Dec/26 - the same two tools the agent will get on day 1, shapes match crud.py
TOOLS = [
    { "type": "function", "function": {
        "name": "get_stats_for_site",
        "description": "Uptime percent and average response time of one monitored site over the last N hours.",
        "parameters": { "type": "object", "properties": {
            "site_id": { "type": "integer", "description": "Site id" },
            "hours":   { "type": "integer", "description": "Window length in hours, 1-720" },
        }, "required": [ "site_id", "hours" ] },
    } },
    { "type": "function", "function": {
        "name": "get_checks_for_site",
        "description": "Recent individual checks of one site, newest first: time, up/down, status code, error.",
        "parameters": { "type": "object", "properties": {
            "site_id": { "type": "integer", "description": "Site id" },
            "limit":   { "type": "integer", "description": "How many checks, 1-500" },
        }, "required": [ "site_id", "limit" ] },
    } },
]

QUESTIONS = [
    ( "simple",   "What was the uptime of site 4 over the last 24 hours?" ),
    ( "compound", "Site 5 looked unstable this week. Give me its uptime for the last 7 days "
                  "and show the 10 most recent checks." ),
]


# AM 01/Dec/26 - same minimal .env reader as check_groq_key.py
def read_key() -> str:
    for line in ENV_FILE.read_text( encoding = "utf-8" ).splitlines():
        if line.strip().startswith( "GROQ_API_KEY=" ):
            return line.split( "=", 1 )[ 1 ].strip().strip( '"' ).strip( "'" )
    sys.exit( "no key" )


# AM 01/Dec/26 - one request; returns the tool calls the model asked for
def ask( client: httpx.Client, model: str, question: str ) -> tuple[ list, float, str ]:
    started  = time.monotonic()
    response = client.post( API_URL, json = {
        "model":       model,
        "messages":    [ { "role": "user", "content": question } ],
        "tools":       TOOLS,
        "tool_choice": "auto",
    } )
    elapsed = time.monotonic() - started
    if response.status_code != 200:
        return [], elapsed, f"HTTP {response.status_code}: {response.text[ :160 ]}"
    message = response.json()[ "choices" ][ 0 ][ "message" ]
    calls   = [
        ( call[ "function" ][ "name" ], json.loads( call[ "function" ][ "arguments" ] ) )
        for call in message.get( "tool_calls" ) or []
    ]
    return calls, elapsed, ( message.get( "content" ) or "" )[ :120 ]


key = read_key()
with httpx.Client( headers = { "Authorization": f"Bearer {key}" }, timeout = 60 ) as client:
    for model in MODELS:
        print( f"\n=== {model} ===" )
        for label, question in QUESTIONS:
            calls, elapsed, text = ask( client, model, question )
            print( f"  [{label}] {elapsed:.1f}s, tool calls: {len( calls )}" )
            for name, args in calls:
                print( f"      {name}( {args} )" )
            if not calls:
                print( f"      no tool call. text: {text!r}" )
