import asyncio

import httpx
import pytest

from agentos.api.app import create_app
from agentos.events.store import EventStore


@pytest.fixture
async def client(tmp_path):
    store = EventStore(f"sqlite+aiosqlite:///{tmp_path / 'api.db'}")
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


async def test_start_run_and_read_events(client):
    r = await client.post("/runs", json={"goal": "2+3?"})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    evs = []
    for _ in range(50):
        resp = await client.get(f"/runs/{run_id}/events")
        evs = resp.json() if resp.status_code == 200 else []
        if evs and evs[-1]["type"] == "RunCompleted":
            break
        await asyncio.sleep(0.05)
    assert evs[-1]["type"] == "RunCompleted"
    assert "5" in evs[-1]["payload"]["text"]
    assert (await client.get("/runs")).json()[0]["run_id"] == run_id


async def test_unknown_run_404(client):
    assert (await client.get("/runs/nope/events")).status_code == 404


async def test_sse_streams_until_terminal(client):
    run_id = (await client.post("/runs", json={"goal": "go"})).json()["run_id"]
    types = []
    async with client.stream("GET", f"/runs/{run_id}/stream") as resp:
        async for line in resp.aiter_lines():
            if line.startswith("event: "):
                types.append(line[7:])
    assert types[0] == "RunStarted" and types[-1] == "RunCompleted"
