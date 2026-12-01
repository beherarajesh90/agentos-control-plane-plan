"""S2: approval decision API, expiry, wake-ups, and restart while parked (end to end)."""

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from agentos.api import app as app_module
from agentos.api.app import create_app
from agentos.events.schema import EventType
from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider
from agentos.orchestrator.supervisor import RunSupervisor

E = EventType
ECHO = str(Path(__file__).parent / "fixtures" / "echo_server.py")
AUTH = {"Authorization": "Bearer t0ken"}


class FakeClock:
    def __init__(self):
        self.t = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += timedelta(seconds=seconds)


def llm(calls=(), text=""):
    return LLMResponse(
        model="m", text=text, tool_calls=list(calls), usage=Usage(input_tokens=1, output_tokens=1)
    )


def shout(id="c1", text="hi"):
    return ToolCall(id=id, name="echo__shout", arguments={"text": text})


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-not-real")


def use_provider(monkeypatch, provider):
    monkeypatch.setattr(app_module, "OpenAICompatProvider", lambda: provider)


def http(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def connect_echo(c):
    cfg = {"name": "echo", "transport": "stdio", "command": sys.executable, "args": [ECHO]}
    assert (await c.post("/admin/mcp/servers", json=cfg, headers=AUTH)).status_code == 201


async def start(c, ttl=None, tools=("echo__shout",)):
    policy = {} if ttl is None else {"approval_ttl_s": ttl}
    body = {
        "goal": "shout hi",
        "agent": {"name": "r", "instructions": "x", "model": "openrouter/free", "tools": list(tools), "policy": policy},
    }
    r = await c.post("/admin/runs", json=body, headers=AUTH)
    assert r.status_code == 202, r.text
    return r.json()["run_id"]


async def events(c, run_id):
    return (await c.get(f"/admin/runs/{run_id}/events", headers=AUTH)).json()


async def wait_for(c, run_id, type_, timeout=5.0):
    for _ in range(int(timeout / 0.05)):
        evs = await events(c, run_id)
        hit = [e for e in evs if e["type"] == type_]
        if hit:
            return hit[0]
        await asyncio.sleep(0.05)
    raise AssertionError(f"no {type_} in {[e['type'] for e in evs]}")


async def wait_parked(c, app, run_id):
    req = await wait_for(c, run_id, "ApprovalRequested")
    for _ in range(100):  # the task releases right after parking
        if run_id not in app.state.supervisor.active:
            return req
        await asyncio.sleep(0.02)
    raise AssertionError("task still held while parked")


async def decide(c, approval_id, decision="approve", **kw):
    return await c.post(
        f"/admin/approvals/{approval_id}/decision", json={"decision": decision, **kw}, headers=AUTH
    )


def count(evs, type_):
    return sum(1 for e in evs if e["type"] == type_)


async def test_parked_run_holds_no_task_and_approval_resumes_it_once(store, monkeypatch):
    provider = ScriptedProvider([llm([shout()]), llm(text="done")])
    use_provider(monkeypatch, provider)
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            assert app.state.supervisor.active == {}  # nothing held while waiting
            assert req["payload"]["expires_at"] and req["payload"]["policy"]["source"] == "default"
            r = await decide(c, req["event_id"])
            assert r.status_code == 200 and r.json()["status"] == "granted"
            done = await wait_for(c, run_id, "RunCompleted")
            evs = await events(c, run_id)
            assert count(evs, "ToolCalled") == 1 and count(evs, "ToolResult") == 1
            assert done["payload"]["text"] == "done"


async def test_same_decision_is_idempotent_and_conflicting_decision_is_409(store, monkeypatch):
    use_provider(monkeypatch, ScriptedProvider([llm([shout()]), llm(text="done")]))
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            assert (await decide(c, req["event_id"])).status_code == 200
            again = await decide(c, req["event_id"])
            assert again.status_code == 200 and again.json()["status"] == "granted"
            flip = await decide(c, req["event_id"], "reject")
            assert flip.status_code == 409 and "granted" in flip.text
            await wait_for(c, run_id, "RunCompleted")
            assert count(await events(c, run_id), "ApprovalGranted") == 1


async def test_concurrent_approvals_record_exactly_one_event(store, monkeypatch):
    use_provider(monkeypatch, ScriptedProvider([llm([shout()]), llm(text="done")]))
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            rs = await asyncio.gather(*[decide(c, req["event_id"]) for _ in range(6)])
            assert all(r.status_code == 200 for r in rs)
            await wait_for(c, run_id, "RunCompleted")
            evs = await events(c, run_id)
            assert count(evs, "ApprovalGranted") == 1 and count(evs, "ToolCalled") == 1


async def test_reject_via_api_continues_the_run_without_running_the_tool(store, monkeypatch):
    provider = ScriptedProvider([llm([shout()]), llm(text="ok skipped")])
    use_provider(monkeypatch, provider)
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            assert (await decide(c, req["event_id"], "reject", reason="too risky")).status_code == 200
            await wait_for(c, run_id, "RunCompleted")
            assert count(await events(c, run_id), "ToolCalled") == 0
            seen = provider.requests[-1].messages[-1].tool_results[0].content
            assert "too risky" in seen and "<untrusted_tool_output" not in seen  # reviewer text is plain


async def test_approve_after_cancel_is_409(store, monkeypatch):
    use_provider(monkeypatch, ScriptedProvider([llm([shout()])]))
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            await store.append(run_id, E.RUN_CANCELLED, {"by": "admin"}, tenant_id="private")
            r = await decide(c, req["event_id"])
            assert r.status_code == 409 and "ended" in r.text


async def test_unknown_and_foreign_tenant_approvals_are_404(store, monkeypatch):
    app = create_app(store)
    foreign = await store.append("d1", E.APPROVAL_REQUESTED, {"call": {}, "expires_at": "2099-01-01T00:00:00+00:00"}, tenant_id="demo")
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            assert (await decide(c, "nope")).status_code == 404
            assert (await decide(c, foreign.event_id)).status_code == 404
            assert (await c.post(f"/admin/approvals/x/decision", json={"decision": "approve"})).status_code == 401


async def test_expired_request_is_rejected_by_the_sweeper_and_the_run_resumes(store, monkeypatch):
    clock = FakeClock()
    provider = ScriptedProvider([llm([shout()]), llm(text="done")])
    use_provider(monkeypatch, provider)
    app = create_app(store, clock=clock)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c, ttl=60)
            req = await wait_parked(c, app, run_id)
            assert await app.state.expire_pending() == 0  # not yet due
            clock.advance(61)
            assert await app.state.expire_pending() == 1
            await wait_for(c, run_id, "RunCompleted")
            rej = await wait_for(c, run_id, "ApprovalRejected")
            assert rej["payload"]["decided_by"] == "system" and rej["payload"]["reason"] == "expired"
            assert count(await events(c, run_id), "ToolCalled") == 0
            assert (await decide(c, req["event_id"])).status_code == 410  # one expired state


async def test_late_approval_returns_410_and_records_the_system_rejection(store, monkeypatch):
    clock = FakeClock()
    use_provider(monkeypatch, ScriptedProvider([llm([shout()]), llm(text="done")]))
    app = create_app(store, clock=clock)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c, ttl=60)
            req = await wait_parked(c, app, run_id)
            clock.advance(120)
            r = await decide(c, req["event_id"])
            assert r.status_code == 410
            rej = await wait_for(c, run_id, "ApprovalRejected")
            assert rej["payload"]["decided_by"] == "system"
            await wait_for(c, run_id, "RunCompleted")
            assert count(await events(c, run_id), "ToolCalled") == 0


async def test_edited_arguments_are_schema_validated_and_used(store, monkeypatch):
    provider = ScriptedProvider([llm([shout(text="original")]), llm(text="done")])
    use_provider(monkeypatch, provider)
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            bad = await decide(c, req["event_id"], arguments={"text": 123})
            assert bad.status_code == 422 and count(await events(c, run_id), "ApprovalGranted") == 0
            ok = await decide(c, req["event_id"], arguments={"text": "edited"})
            assert ok.status_code == 200
            await wait_for(c, run_id, "RunCompleted")
            result = [e for e in await events(c, run_id) if e["type"] == "ToolResult"][0]
            assert result["payload"]["content"] == "EDITED"
            assert "arguments edited by reviewer" in provider.requests[-1].messages[-1].tool_results[0].content


async def test_edit_is_refused_when_the_tool_is_no_longer_connected(store, monkeypatch):
    use_provider(monkeypatch, ScriptedProvider([llm([shout()]), llm(text="done")]))
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with http(app) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app, run_id)
            assert (await c.delete("/admin/mcp/servers/echo", headers=AUTH)).status_code == 204
            r = await decide(c, req["event_id"], arguments={"text": "x"})
            assert r.status_code == 409


async def test_restart_while_parked_then_approve_runs_the_tool_exactly_once(store, monkeypatch):
    provider = ScriptedProvider([llm([shout()]), llm(text="done")])
    use_provider(monkeypatch, provider)

    app1 = create_app(store)
    async with app1.router.lifespan_context(app1):
        async with http(app1) as c:
            await connect_echo(c)
            run_id = await start(c)
            req = await wait_parked(c, app1, run_id)
    # app1 is gone (process "restarted"); the run is parked in the log only
    app2 = create_app(store)
    async with app2.router.lifespan_context(app2):
        async with http(app2) as c:
            await asyncio.sleep(0.3)
            assert app2.state.supervisor.active == {}  # startup resumed it, it parked again, no task
            assert count(await events(c, run_id), "ApprovalRequested") == 1  # nothing re-requested
            assert (await decide(c, req["event_id"])).status_code == 200
            await wait_for(c, run_id, "RunCompleted")
            evs = await events(c, run_id)
            assert count(evs, "ToolCalled") == 1 and count(evs, "ToolResult") == 1
            assert count(evs, "RunStarted") == 1


async def test_wake_without_a_model_reads_it_from_the_log(store):
    seen = []

    class Noop:
        async def run(self, *a, **k):
            return None

    def factory(tenant, model):
        seen.append(model)
        return Noop()

    await store.append(
        "r1", E.RUN_STARTED, {"goal": "g", "agent": {"model": "claude-haiku-5-5"}}, tenant_id="private"
    )
    sup = RunSupervisor(store, factory)
    sup.ensure_running("r1", "private")  # an approval or expiry wake-up carries no model
    await asyncio.sleep(0.1)
    assert seen == ["claude-haiku-5-5"]
