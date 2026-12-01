"""S3: user cancel, cascade, interaction with parked approvals and streams."""

import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from agentos.api import app as app_module
from agentos.api.app import create_app
from agentos.events.schema import EventType
from agentos.governance.approvals import pending_approvals
from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider

E = EventType
ECHO = str(Path(__file__).parent / "fixtures" / "echo_server.py")
AUTH = {"Authorization": "Bearer t0ken"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-not-real")


def llm(calls=(), text=""):
    return LLMResponse(model="m", text=text, tool_calls=list(calls), usage=Usage(input_tokens=1, output_tokens=1))


def http(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def connect_echo(c):
    cfg = {"name": "echo", "transport": "stdio", "command": sys.executable, "args": [ECHO]}
    assert (await c.post("/admin/mcp/servers", json=cfg, headers=AUTH)).status_code == 201


def body(tools=("echo__shout",)):
    return {
        "goal": "go",
        "agent": {"name": "r", "instructions": "x", "model": "openrouter/free", "tools": list(tools)},
    }


async def events(c, run_id):
    return (await c.get(f"/admin/runs/{run_id}/events", headers=AUTH)).json()


async def wait_for(c, run_id, type_):
    for _ in range(100):
        hit = [e for e in await events(c, run_id) if e["type"] == type_]
        if hit:
            return hit[0]
        await asyncio.sleep(0.05)
    raise AssertionError(type_)


class Blocking:
    """A provider whose call never returns until released (a run 'in flight')."""

    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def complete(self, request):
        self.started.set()
        await self.release.wait()
        return llm(text="too late")


async def test_cancel_while_running_leaves_nothing_after_the_terminal_event(store, monkeypatch):
    blocking = Blocking()
    monkeypatch.setattr(app_module, "OpenAICompatProvider", lambda: blocking)
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = (await c.post("/admin/runs", json=body(), headers=AUTH)).json()["run_id"]
            await asyncio.wait_for(blocking.started.wait(), 3)
            r = await c.post(f"/admin/runs/{run_id}/cancel", json={"reason": "stop"}, headers=AUTH)
            assert r.status_code == 202 and r.json()["cancelled"] == [run_id]
            blocking.release.set()  # the in-flight model call finishes after the cancel
            await asyncio.sleep(0.2)
            evs = await events(c, run_id)
            assert evs[-1]["type"] == "RunCancelled" and evs[-1]["payload"]["reason"] == "stop"
            assert [e["type"] for e in evs].count("RunCancelled") == 1
            assert app.state.supervisor.active == {}
            assert (await c.post(f"/admin/runs/{run_id}/cancel", headers=AUTH)).status_code == 409


async def test_cancel_while_parked_clears_the_inbox_and_blocks_decisions(store, monkeypatch):
    monkeypatch.setattr(
        app_module,
        "OpenAICompatProvider",
        lambda: ScriptedProvider([llm([ToolCall(id="c1", name="echo__shout", arguments={"text": "x"})])]),
    )
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = (await c.post("/admin/runs", json=body(), headers=AUTH)).json()["run_id"]
            req = await wait_for(c, run_id, "ApprovalRequested")
            assert len(await pending_approvals(store, "private")) == 1
            assert (await c.post(f"/admin/runs/{run_id}/cancel", headers=AUTH)).status_code == 202
            assert await pending_approvals(store, "private") == []  # no zombie approvals
            assert await app.state.expire_pending() == 0
            r = await c.post(
                f"/admin/approvals/{req['event_id']}/decision", json={"decision": "approve"}, headers=AUTH
            )
            assert r.status_code == 409


async def test_cancel_cascades_to_unfinished_children_only(store, monkeypatch):
    app = create_app(store)
    await store.append("root", E.RUN_STARTED, {"agent": {"model": "m"}}, tenant_id="private", agent_id="boss")
    await store.append("root.aaaa1111", E.RUN_STARTED, {"agent": {"model": "m"}}, tenant_id="private", agent_id="w1")
    await store.append("root.bbbb2222", E.RUN_STARTED, {"agent": {"model": "m"}}, tenant_id="private", agent_id="w2")
    await store.append("root.bbbb2222", E.RUN_COMPLETED, {"text": "done"}, tenant_id="private")
    await store.append("other", E.RUN_STARTED, {"agent": {"model": "m"}}, tenant_id="private", agent_id="x")
    sup = app.state.supervisor
    cancelled = await sup.cancel("root", "private", by="admin", reason="stop")
    assert cancelled == ["root", "root.aaaa1111"]  # the finished child is left alone
    child = (await store.read("root.aaaa1111"))[-1]
    assert child.type is E.RUN_CANCELLED and child.payload["reason"] == "parent cancelled"
    assert (await store.last_event("root.bbbb2222")).type is E.RUN_COMPLETED
    assert (await store.last_event("other")).type is E.RUN_STARTED  # unrelated run untouched


async def test_cancel_is_404_for_demo_and_unknown_runs(store):
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            demo_id = (await c.post("/runs", json={"goal": "go"})).json()["run_id"]
            assert (await c.post(f"/admin/runs/{demo_id}/cancel", headers=AUTH)).status_code == 404
            assert (await c.post("/admin/runs/nope/cancel", headers=AUTH)).status_code == 404
            assert (await c.post(f"/admin/runs/{demo_id}/cancel")).status_code == 401


async def test_stream_ends_when_the_run_is_cancelled(store, monkeypatch):
    blocking = Blocking()
    monkeypatch.setattr(app_module, "OpenAICompatProvider", lambda: blocking)
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = (await c.post("/admin/runs", json=body(), headers=AUTH)).json()["run_id"]
            await asyncio.wait_for(blocking.started.wait(), 3)
            seen = []

            async def read_stream():
                async with c.stream("GET", f"/admin/runs/{run_id}/stream", headers=AUTH) as resp:
                    async for line in resp.aiter_lines():
                        if line.startswith("event: "):
                            seen.append(line[7:])

            reader = asyncio.create_task(read_stream())
            await asyncio.sleep(0.2)
            await c.post(f"/admin/runs/{run_id}/cancel", headers=AUTH)
            await asyncio.wait_for(reader, 3)  # the stream closes itself on the terminal event
            assert seen[-1] == "RunCancelled"
            blocking.release.set()
