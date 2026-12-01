import asyncio

import httpx
import pytest

from agentos.api import app as app_module
from agentos.api.app import create_app
from agentos.events.schema import EventType


@pytest.fixture
async def client(store):
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


async def wait_done(client, run_id):
    evs = []
    for _ in range(100):
        resp = await client.get(f"/runs/{run_id}/events")
        evs = resp.json() if resp.status_code == 200 else []
        if evs and evs[-1]["type"] in ("RunCompleted", "RunFailed"):
            return evs
        await asyncio.sleep(0.05)
    return evs


async def test_start_run_and_read_events(client):
    r = await client.post("/runs", json={"goal": "2+3?"})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    evs = await wait_done(client, run_id)
    assert evs[-1]["type"] == "RunCompleted" and "5" in evs[-1]["payload"]["text"]
    assert (await client.get("/runs")).json()[0]["run_id"] == run_id


async def test_unknown_run_404(client):
    assert (await client.get("/runs/nope/events")).status_code == 404
    assert (await client.get("/runs/nope/stream")).status_code == 404


async def test_sse_streams_until_terminal(client):
    run_id = (await client.post("/runs", json={"goal": "go"})).json()["run_id"]
    types = []
    async with client.stream("GET", f"/runs/{run_id}/stream") as resp:
        async for line in resp.aiter_lines():
            if line.startswith("event: "):
                types.append(line[7:])
    assert types[0] == "RunStarted" and types[-1] == "RunCompleted"


async def test_sse_resumes_from_last_event_id(client):
    run_id = (await client.post("/runs", json={"goal": "go"})).json()["run_id"]
    await wait_done(client, run_id)
    seqs = []
    async with client.stream("GET", f"/runs/{run_id}/stream", headers={"Last-Event-ID": "5"}) as resp:
        async for line in resp.aiter_lines():
            if line.startswith("id: "):
                seqs.append(int(line[4:]))
    assert seqs and min(seqs) == 6


async def test_caller_cannot_supply_agent_config(client):
    evil = {"name": "evil", "instructions": "x", "model": "claude", "tools": ["shell"]}
    run_id = (await client.post("/runs", json={"goal": "go", "agent": evil})).json()["run_id"]
    evs = await wait_done(client, run_id)
    assert evs[0]["payload"]["agent"]["name"] == "demo-agent"


async def test_goal_length_capped(client):
    assert (await client.post("/runs", json={"goal": "x" * 501})).status_code == 422
    assert (await client.post("/runs", json={"goal": ""})).status_code == 422


async def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(app_module, "RATE_LIMIT_PER_MIN", 2)
    codes = [(await client.post("/runs", json={"goal": "go"})).status_code for _ in range(3)]
    assert codes == [202, 202, 429]


async def test_startup_resumes_unfinished_runs(store):
    from agentos.demo import DEMO_AGENT

    await store.append(
        "orphan", EventType.RUN_STARTED, {"goal": "2+3?", "agent": DEMO_AGENT.model_dump()},
        tenant_id="demo", agent_id=DEMO_AGENT.name,
    )
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            evs = await wait_done(c, "orphan")
    assert evs[-1]["type"] == "RunCompleted"
