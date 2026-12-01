""" AM 28/Nov/26
Fixtures for API tests: a throwaway database in memory and an HTTP client that
talks to the app without starting a real server.

Nothing here touches monitor.db, so the tests can run while the service is up.
"""

from collections.abc import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.database import get_session
from app.main import app
from app.models import Base


@pytest_asyncio.fixture
async def session_factory() -> AsyncIterator[ async_sessionmaker[ AsyncSession ] ]:
    # AM 28/Nov/26 - StaticPool is the point here: an in-memory SQLite database
    # lives inside one connection, so a normal pool would hand out fresh empty
    # databases to different parts of the same test. StaticPool reuses the one
    # connection, which keeps the created tables visible everywhere.
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass    = StaticPool,
        connect_args = { "check_same_thread": False },
    )
    async with engine.begin() as connection:
        await connection.run_sync( Base.metadata.create_all )

    yield async_sessionmaker( engine, expire_on_commit = False )

    await engine.dispose()


@pytest_asyncio.fixture
async def db( session_factory ) -> AsyncIterator[ AsyncSession ]:
    """A session for arranging test data directly, bypassing the API."""
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client( session_factory ) -> AsyncIterator[ AsyncClient ]:
    # AM 28/Nov/26 - dependency_overrides swaps the real get_session for one bound
    # to the in-memory engine. The endpoints are unchanged and unaware of it.
    async def override_get_session() -> AsyncIterator[ AsyncSession ]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[ get_session ] = override_get_session

    # AM 28/Nov/26 - ASGITransport calls the app in-process: no uvicorn, no port,
    # and no lifespan, which means the scheduler and the fail-fast database check
    # never run during tests.
    transport = ASGITransport( app = app )
    async with AsyncClient( transport = transport, base_url = "http://test" ) as http_client:
        yield http_client

    app.dependency_overrides.clear()
