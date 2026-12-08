# Uptime Monitor

**English** | [Русский](README.ru.md) | [Deutsch](README.de.md)

Asynchronous website uptime monitoring service built with **FastAPI** and **asyncio**.

You register websites through a REST API. A background scheduler then checks all of
them concurrently on a fixed interval (via `httpx`), and stores the history of every
check - status code, response time, and whether the site was up.

> An MVP built around real async I/O: concurrent network checks with a bounded
> concurrency limit, a background task in the application lifespan, a layered
> architecture, and dependency injection.

On top of it, an [LLM assistant](#llm-assistant) answers questions about the
monitoring data in plain language. Here it is on the [demo data](#demo-data):

![The assistant answering four questions on the demo data](assets/demo.gif)

---

## Tech stack

| Area | Choice |
| --- | --- |
| Language | Python 3.14 |
| Web framework | FastAPI + Uvicorn (ASGI) |
| API docs | Swagger UI / OpenAPI (auto-generated) |
| HTTP client | httpx (async) |
| Database | SQLite via SQLAlchemy 2.0 (async) + aiosqlite |
| Validation / settings | Pydantic v2, pydantic-settings |
| LLM assistant | LangChain (tool-calling agent) + Groq, model `openai/gpt-oss-120b` |
| Incident search (RAG) | Chroma, embedded; local embeddings (all-MiniLM-L6-v2 via ONNX) |
| Tests | pytest, pytest-asyncio |
| Packaging | uv |
| Containerization | Docker |

---

## Project layout

```
app/
  main.py            # FastAPI app + lifespan (starts the background scheduler)
  config.py          # Settings (overridable via environment variables)
  database.py        # Async engine, session factory, fail-fast DB guard
  models.py          # SQLAlchemy models: Site, CheckResult
  schemas.py         # Pydantic schemas (API input/output)
  crud.py            # Database operations (no HTTP knowledge)
  installation.py    # One-off setup: create tables, or seed the demo data
  demo.py            # Demo data: 5 sites, 60 days of checks, notes on incidents
  routers/
    sites.py         # /sites endpoints
  monitor/
    checker.py       # check_site(): checks ONE site (pure network, no DB)
    scheduler.py     # run_monitor(): background loop, concurrent checks
  assistant/
    tools.py         # LLM tools: thin wrappers over crud
    agent.py         # ask(): tool-calling agent on Groq
    incidents.py     # IncidentStore: notes on past incidents, search by meaning (Chroma)
tests/
  conftest.py        # in-memory database and in-process HTTP client for the tests
  test_api.py        # /sites endpoints: list, check history, stats
  test_checker.py    # check_site() against a fake transport, no real network
  test_database.py   # tests for the fail-fast DB guard
  test_incidents.py  # the incident store and its tool, on a temporary Chroma store
  test_demo.py       # the demo data: planned incidents in the checks, notes match them
  test_tools.py      # what get_checks_for_site reports about its own span
scripts/
  bench_async.py         # sequential vs concurrent checks of 50 real sites
  check_groq_key.py      # is the Groq API key in .env valid
  probe_tool_calling.py  # which tool each Groq model calls for sample questions
  compare_models.py      # the assistant on two models against known data
  ask.py                 # ask the assistant from the command line (--demo: on the demo data)
```

The layers are kept separate: `checker` knows the network but not the database,
`crud` knows the database but not HTTP, and `scheduler` is the only place they meet.

---

## Setup

Requires [uv](https://docs.astral.sh/uv/). Install dependencies:

```bash
uv sync
```

This creates a local virtual environment (`.venv`) and installs everything from
`uv.lock`.

Optional, only for the [LLM assistant](#llm-assistant): copy
`.env.example` to `.env` and put a free Groq API key there
([console.groq.com/keys](https://console.groq.com/keys), no card required).
Monitoring and tests run without it. `.env` is git-ignored.

> **Run all commands from the project root.** The database path is relative, so
> starting from another directory makes the app look for the database in the wrong
> place - and it will refuse to start rather than create an empty one.

---

## Database

The application never creates the database on its own (fail-fast: if the database
is missing, it refuses to start instead of silently making an empty one). Create it
once with the installation command:

```bash
uv run python -m app.installation
```

To drop and recreate all tables (**erases all data**):

```bash
uv run python -m app.installation --force
```

Demo data for the assistant goes into a separate database and never touches
`monitor.db`: see [Demo data](#demo-data).

---

## Running the server

```bash
uv run uvicorn app.main:app --reload
```

Then open the interactive API docs (Swagger UI):

```
http://127.0.0.1:8000/docs
```

On startup the background scheduler begins checking active sites. Round summaries
are logged to the console, for example:

```
Round done: 6 checked, 4 down, took 5.02s
```

---

## Run with Docker

Build the image:

```bash
docker build -t uptime-monitor .
```

Create the database once, inside a mounted volume so it survives restarts:

```bash
docker run --rm -v ./data:/app/data uptime-monitor python -m app.installation
```

Run the service (maps port 8000 and the `./data` volume):

```bash
docker run -d -p 8000:8000 -v ./data:/app/data --restart unless-stopped --name uptime uptime-monitor
```

Open http://127.0.0.1:8000/docs. Follow logs with `docker logs -f uptime`, stop with
`docker stop uptime`. The database lives in the `./data` volume (via `DATABASE_URL`),
so it survives container restarts and removal. A named volume
(`-v uptime-db:/app/data`) works just as well; the bind mount is used here to keep
the database file visible from the host.

### On Windows with WSL2

Verified against Docker Engine installed inside a WSL2 distribution, without Docker
Desktop: the build, the service and the scheduler writing to SQLite through the bind
mount all work, and the published port is reachable from Windows at
`127.0.0.1:8000`.

One caveat: WSL2 shuts its virtual machine down once nothing is using it, and the
container stops along with it. `--restart unless-stopped` brings the container back
as soon as the distribution and `docker.service` start again, so no data is lost.
For continuous operation keep a WSL session open.

---

## Configuration

All settings have defaults and can be overridden with environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `CHECK_INTERVAL_SECONDS` | `30` | Pause between check rounds |
| `REQUEST_TIMEOUT_SECONDS` | `5` | httpx timeout for one request (applied per phase) |
| `MAX_CONCURRENT_CHECKS` | `20` | Max checks running at the same time |
| `CHECK_DEADLINE_SECONDS` | `15` | Hard deadline for one check - backstop above the httpx timeout |
| `ROUND_TIMEOUT_SECONDS` | `120` | Hard deadline for a whole round; on expiry it is aborted and the scheduler continues |
| `DATABASE_URL` | `sqlite+aiosqlite:///./monitor.db` | Database connection string |
| `GROQ_API_KEY` | none | API key for the LLM assistant; only the assistant needs it |
| `ASSISTANT_MODEL` | `openai/gpt-oss-120b` | Groq model the assistant uses |
| `ASSISTANT_TIMEOUT` | `30` | Timeout for one LLM request, in seconds |
| `INCIDENTS_PATH` | `./incidents` | Folder of the Chroma store with notes on past incidents |

Besides real environment variables, the settings are read from `.env` in the
project root. In Docker, `.env` is never copied into the image; pass it at run time
with `docker run --env-file .env ...`.

Example (Windows PowerShell):

```powershell
$env:CHECK_INTERVAL_SECONDS = 10
uv run uvicorn app.main:app
```

---

## API

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/sites` | Add a site: `{ "url": "...", "name": "..." }` |
| `GET` | `/sites` | List all sites, each with its most recent check |
| `GET` | `/sites/{id}` | Get one site |
| `DELETE` | `/sites/{id}` | Delete a site and its history |
| `GET` | `/sites/{id}/checks?limit=50` | Recent check history, newest first (`limit` 1-500) |
| `GET` | `/sites/{id}/stats?hours=24` | Uptime and average response time over a window (`hours` 1-720) |

A site counts as **up** if it answered and the status code is below 500. A `4xx`
still counts as up (the server is healthy, the request is the problem); only
timeouts, connection errors, and `5xx` count as down.

`/stats` returns `uptime_percent`, `avg_response_time_ms`, `checks_total`,
`checks_failed` and `period_hours`. When the window holds no checks at all, both
averages come back as `null` rather than `0`: a site nobody has checked yet is not
the same as a site that was down the whole time.

`GET /sites` adds `last_check` to every site: its newest check, or `null` if the
scheduler has not reached the site yet. One request answers "which sites are down
right now".

---

## Trying a single check

`checker.py` is a library module (no command-line entry point). To try one check
interactively, use the Python REPL:

```bash
uv run python
```

```python
import asyncio, httpx
from app.monitor.checker import check_site

async def try_url(url):
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
        return await check_site(client, url)

asyncio.run(try_url("https://example.com"))
# CheckOutcome(is_up=True, status_code=200, response_time_ms=120.4, error=None)

asyncio.run(try_url("https://httpbin.org/status/500"))
# CheckOutcome(is_up=False, status_code=500, response_time_ms=310.0, error='http_500')
```

---

## Why async

A check spends almost all of its time waiting: DNS, connecting, TLS, the server
preparing the answer. Checked one after another, a round takes the sum of all those
waits. Checked concurrently, the waits overlap, and the round takes about as long as
the slowest few sites.

`scripts/bench_async.py` measures exactly that: 50 real public sites, the real
`check_site`, the default settings (5 s timeout, at most 20 checks at once):

| Mode | 50 sites |
| --- | --- |
| Sequential | 35.3 s |
| Concurrent (`asyncio.gather` + semaphore of 20) | 3.4 s |

About 10x faster. The sequential round is pinned to the sum of all response times
(36.3 s in that run); the concurrent one is bounded by the slowest answers (2.2 s)
plus waiting for a free semaphore slot. The gain comes from waiting on the network,
not from computing: CPU-heavy work would get nothing from async.

```bash
uv run python scripts/bench_async.py
```

The numbers depend on the network; measured in December 2026 on a home connection.

---

## LLM assistant

Questions about the monitoring data in plain language: "which sites are down right
now?", "why did the shop go down last night, timeouts or server errors?". A
tool-calling agent (LangChain + Groq) decides which data it needs, calls the existing
queries as tools, and answers from their results only.

The model never touches the database. All it can do is ask for one of four tools:

| Tool | Wraps | Used for |
| --- | --- | --- |
| `list_sites` | `crud.list_sites_with_last_check` | finding a site id by name or URL, seeing what is down now |
| `get_stats_for_site` | `crud.get_stats_for_site` | uptime and average response time over N hours |
| `get_checks_for_site` | `crud.get_checks_for_site` | recent individual checks with error tags |
| `search_past_incidents` | `IncidentStore.search` (Chroma) | notes on past incidents: "has this happened before?" |

The tools return the same JSON as the REST API (built by the same Pydantic schemas),
and an unknown site comes back as an error message the model can explain, not as a
crash.

Ask from the command line, against your `monitor.db` (works from any folder: the
script switches to the project root itself):

```bash
uv run python scripts/ask.py "Which sites are down right now?"
uv run python scripts/ask.py          # interactive: several questions, empty line to quit
```

```
  -> list_sites()
  -> get_checks_for_site(limit=3, site_id=8)

The site http-500 is down because its last checks all returned HTTP 500 ...

  [openai/gpt-oss-120b, 2.9s]
```

The lines with `->` are the tool calls the agent made before answering. A missing
key, a missing database, Groq's rate limit or a timeout end with one clear line
instead of a traceback. So does a question that needs more data than Groq's free
tier takes in one request (HTTP 413). Every question, its tool calls, the answer and
any failure with its full traceback go to `ask.log` in the project root (git-ignored).
There is no HTTP endpoint for the assistant on purpose: the command line is enough
for a single user, and the agent core (`ask()`) is ready for one if a UI ever needs it.

**Answering only for what it has seen.** A tool result tells which span it covers:
`get_checks_for_site` returns the time span of its checks and whether older ones
exist. The agent is told to answer only for that span and to say what it cannot see,
instead of taking the last few checks for the whole history. This is a prompt rule,
so it lowers the risk of a confident wrong answer but does not rule it out.

**Why `openai/gpt-oss-120b`.** `scripts/compare_models.py` seeds an in-memory
database with known data, prints the correct numbers, and asks six questions through
the real agent loop on two models. Both `gpt-oss-120b` and `qwen3.8-27b` answered
6 of 6 correctly, including a question in Russian and one about a site that does not
exist. gpt-oss took 1.6-3.7 s per question, Qwen 2.3-43 s: the same accuracy with a
predictable latency.

### Past incidents: a small RAG

A note is a short English text about one incident of one site: what happened, when,
and why. `search_past_incidents` returns the notes closest in meaning to the query, so
"certificate problem" finds "the TLS certificate expired" without a single shared
word. That is the retrieval part; the agent does the rest: the notes it gets back go
into its context, and it writes the answer from them.

- **No extra service.** Chroma runs inside the process, the store is a folder
  (`INCIDENTS_PATH`). Embeddings are computed locally by Chroma's built-in model
  (all-MiniLM-L6-v2 through ONNX, no PyTorch), downloaded once on first use, about
  80 MB. Chroma's anonymous telemetry is switched off.
- **English inside, any language outside.** The built-in model knows English only:
  a Russian query lands about equally far from every note. So the agent writes the
  search query in English itself, whatever the language of the question.
- **"Nothing similar" is an answer too.** A vector search always returns the nearest
  notes, even when none is about the question. Hits beyond a distance threshold
  (`MAX_DISTANCE`, measured on sample notes) are dropped, so the agent gets an empty
  list instead of a wrong match.
- **A note is about the past.** The agent is told to say that a note is a past case
  and to check the current state with the other tools.

For now only the demo has notes. The real store stays empty until there is a way to
fill it, and the assistant answers that no notes are set up.

### Demo data

To see the assistant at work without monitoring real sites for weeks:

```bash
uv run python -m app.installation --demo
uv run python scripts/ask.py --demo "Shop had timeouts at night last week. Has this happened before?"
```

```
  -> list_sites()
  -> search_past_incidents(query=timeouts at night, site_id=1)
  -> get_checks_for_site(limit=10, site_id=1)

Yes. A similar issue was recorded for the shop from 2026-10-27 to 2026-10-29: every
check between 03:00 and 03:15 UTC timed out because a nightly database backup locked
the orders tables. It was fixed by moving the backup to a read-replica. Recent checks
(last hour) show the site is up with normal response times.

  [openai/gpt-oss-120b, 11.3s]
```

The first command builds `demo.db` and `demo-incidents/` from scratch: five made-up
sites on `example.com`, 60 days of checks every 5 minutes, and notes on four of five
incidents. Its paths are fixed in `app/demo.py`, and `DATABASE_URL` and
`INCIDENTS_PATH` do not affect them: a forgotten environment variable cannot send
made-up incidents into `monitor.db`. The demo sites are inactive, so a server started
on the demo database by mistake never checks them. Dates are counted from the moment
of seeding; seed again before showing the demo, or "last week" drifts away.

| Site | What happened | Note |
| --- | --- | --- |
| shop | timeouts 03:00-03:15, three nights about 40 days ago and three nights last week | one, on the first time: the nightly backup |
| api | unreachable for 3 hours about 20 days ago | the TLS certificate expired |
| blog | unreachable for 2 hours about 10 days ago | DNS records lost in a move |
| app | HTTP 502 for 20 minutes yesterday | none: a fresh case nobody wrote up |
| docs | answers of 3.5-4.8 s for two days, still up | search index rebuilt on the same server |

The shop is what the demo is built around: last week's timeouts have no note of their
own, and the agent connects them to the old one by meaning.

---

## Tests

```bash
uv run pytest
```

No test touches `monitor.db` or `demo.db`: `check_site` runs against
`httpx.MockTransport`, the API tests against an in-memory SQLite database, the
incident tests against a temporary Chroma store. No test calls the LLM: the tools are
called directly, the way the agent calls them. The only network access is the
one-time download of the embedding model on the first run.

---

## Roadmap

- A tool that merges failed checks into outages ("down 16:40-17:00, HTTP 502"), so
  the assistant can say when a site went down beyond its last 50 checks
- The agent writes notes itself after an investigation, with checks in code against
  junk notes
