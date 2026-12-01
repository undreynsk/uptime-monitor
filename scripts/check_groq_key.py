""" AM 01/Dec/26
One-off check that the Groq key in .env works. Lists the available models.
Never prints the key itself, only facts about it.
"""

import sys
from pathlib import Path

import httpx

# AM 01/Dec/26 - .env in the project root, resolved from this file: works from any clone and any cwd
ENV_FILE = Path( __file__ ).resolve().parent.parent / ".env"
API_URL  = "https://api.groq.com/openai/v1/models"


# AM 01/Dec/26 - minimal .env parser: the key is read here and stays in memory only
def read_key() -> str | None:
    if not ENV_FILE.exists():
        return None
    for line in ENV_FILE.read_text( encoding = "utf-8" ).splitlines():
        line = line.strip()
        if line.startswith( "GROQ_API_KEY=" ):
            return line.split( "=", 1 )[ 1 ].strip().strip( '"' ).strip( "'" ) or None
    return None


key = read_key()
if key is None:
    sys.exit( "GROQ_API_KEY is missing from .env or empty" )

# AM 01/Dec/26 - format checks only, no characters of the secret are printed
print( "key found, length:", len( key ) )
print( "Groq format (gsk_...):", key.startswith( "gsk_" ) )
if key.startswith( "xai-" ):
    print( "WARNING: this is an xAI (Grok) key, not a Groq key" )

try:
    response = httpx.get( API_URL, headers = { "Authorization": f"Bearer {key}" }, timeout = 20 )
except httpx.HTTPError as error:
    sys.exit( f"network error: {type( error ).__name__}: {error}" )

print( "HTTP", response.status_code )
if response.status_code != 200:
    # AM 01/Dec/26 - error bodies from Groq do not echo the key back
    print( response.text[ :400 ] )
    sys.exit( 1 )

models = sorted( response.json()[ "data" ], key = lambda m: m[ "id" ] )
print( "models available:", len( models ) )
for model in models:
    active  = "" if model.get( "active", True ) else "  (inactive)"
    context = model.get( "context_window" )
    print( f"  {model[ 'id' ]:50} ctx={context}{active}" )
