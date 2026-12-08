from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# AM 02/Dec/26 - .env in the project root, resolved from this file rather than from the
# working directory: scripts and tools started from any folder find the same file.
# In Docker it is simply absent (.dockerignore) and the key comes from --env-file.
ENV_FILE = Path( __file__ ).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    # AM 01/Dec/26 - values come from real environment variables first, then from
    # .env. A missing .env is not an error. extra="ignore" keeps an unrelated line
    # in .env from crashing the app at import time.
    model_config = SettingsConfigDict( env_file = ENV_FILE, extra = "ignore" )

    check_interval_seconds: int = 30
    request_timeout_seconds: float = 5.0
    max_concurrent_checks: int = 20
    # AM 23/Jul/26 - hard deadline for ONE check: a backstop above the httpx timeout.
    # httpx applies its timeout per phase (connect, read, ...), and its read timeout
    # only bounds the gap between chunks - so a slow or dripping server can stretch a
    # check far past request_timeout_seconds. Keep this comfortably larger than
    # request_timeout_seconds so httpx's own, more precise errors normally win.
    check_deadline_seconds: float = 15.0
    # AM 22/Jul/26 - hard upper bound for one whole round. Per-request timeouts alone
    # do not guarantee it: the httpx read timeout means "time between bytes", not total
    # time, and database calls have no timeout at all. A stuck round is cut off here
    # and the scheduler moves on to the next one.
    round_timeout_seconds: float = 120.0
    # AM 18/Jul/26 - the app never creates this database itself,
    # it is created once by 'uv run python -m app.installation'
    database_url: str = "sqlite+aiosqlite:///./monitor.db"

    # AM 01/Dec/26 - LLM assistant. SecretStr prints as '**********' in repr, logs and
    # tracebacks; the real value is reachable only through .get_secret_value().
    # Optional on purpose: monitoring and tests run without a key, only the
    # assistant refuses to start without one.
    groq_api_key:      SecretStr | None = None
    assistant_model:   str   = "openai/gpt-oss-120b"
    assistant_timeout: float = 30.0   # AM 01/Dec/26 - seconds for one LLM request

    # AM 05/Dec/26 - folder of the Chroma store with notes on past incidents (the
    # assistant's search_past_incidents). Relative, like the database path, so a demo
    # runs with its own folder next to its own database: INCIDENTS_PATH=./demo-incidents
    incidents_path: str = "./incidents"

    # AM 02/Dec/26 - no rate limit of our own on the assistant, by decision: for a local
    # pet project on Groq's free tier it is not worth the code. What guards the quota:
    # MAX_STEPS in assistant/agent.py caps the model calls of ONE question, and Groq's
    # own limits answer 429 when the quota is spent. If the service is ever exposed
    # beyond localhost, a budget of LLM calls per hour / per day belongs here, e.g.
    # assistant_llm_calls_per_hour and assistant_llm_calls_per_day.


settings = Settings()
