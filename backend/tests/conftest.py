import os

import pytest

from agentos.events.store import Base, EventStore


@pytest.fixture
async def store(tmp_path):
    """SQLite by default; set TEST_DATABASE_URL to run the suite against Postgres."""
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path / 'events.db'}"
    s = EventStore(url)
    async with s.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await s.init()
    yield s
    await s.close()
