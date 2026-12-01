import sys
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from agentos.api import app as app_module
from agentos.api.app import create_app
from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider

ECHO = str(Path(__file__).parent / "fixtures" / "echo_server.py")
AUTH = {"Authorization": "Bearer t0ken"}


def resp(text="", calls=()):
    return LLMResponse(
        model="claude-haiku-5-5",
        text=text,
        tool_calls=list(calls),
        usage=Usage(input_tokens=100, output_tokens=50),
    )


@pytest.fixture
async def client(store, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-not-real")
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


async def connect_echo(client):
    cfg = {"name": "echo", "transport": "stdio", "command": sys.executable, "args": [ECHO]}
    r = await client.post("/admin/mcp/servers", json=cfg, headers=AUTH)
    assert r.status_code == 201, r.text


def spec(**kw):
    base = {
        "name": "reader",
        "instructions": "use tools",
        "model": "claude-haiku-5-5",
        "tools": ["echo__shout"],
        "policy": {"rules": [{"match": "echo__*", "action": "allow"}]},
    }
    return {"goal": "shout hi", "agent": {**base, **kw}}


async def wait_done(client, path):
    import asyncio

    evs = []
    for _ in range(100):
        r = await client.get(path, headers=AUTH)
        evs = r.json() if r.status_code == 200 else []
        if evs and evs[-1]["type"] in ("RunCompleted", "RunFailed"):
            return evs
        await asyncio.sleep(0.05)
    return evs


async def test_private_run_is_invisible_to_public_routes(client, monkeypatch):
    await connect_echo(client)
    script = [resp(calls=[ToolCall(id="t1", name="echo__shout", arguments={"text": "hi"})]), resp("HI")]
    monkeypatch.setattr(app_module, "AnthropicProvider", lambda: ScriptedProvider(script))
    r = await client.post("/admin/runs", json=spec(), headers=AUTH)
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    evs = await wait_done(client, f"/admin/runs/{run_id}/events")
    assert evs[-1]["type"] == "RunCompleted"
    assert {e["tenant_id"] for e in evs} == {"private"}
    # not listed, not readable, not streamable without admin
    assert run_id not in [x["run_id"] for x in (await client.get("/runs")).json()]
    assert (await client.get(f"/runs/{run_id}/events")).status_code == 404
    assert (await client.get(f"/runs/{run_id}/stream")).status_code == 404
    assert (await client.get(f"/admin/runs/{run_id}/events")).status_code == 401
    assert run_id in [x["run_id"] for x in (await client.get("/admin/runs", headers=AUTH)).json()]


async def test_demo_run_not_readable_through_admin_routes(client):
    run_id = (await client.post("/runs", json={"goal": "go"})).json()["run_id"]
    assert (await client.get(f"/admin/runs/{run_id}/events", headers=AUTH)).status_code == 404


async def test_admin_run_requires_token_and_api_key(client, monkeypatch):
    await connect_echo(client)
    assert (await client.post("/admin/runs", json=spec())).status_code == 401
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert (await client.post("/admin/runs", json=spec(), headers=AUTH)).status_code == 503


@pytest.mark.parametrize(
    "bad",
    [
        {"tools": ["*"]},
        {"tools": []},
        {"max_cost_usd": 50},
        {"max_steps": 500},
        {"model": "gpt-unknown"},
        {"tools": ["nothing__matches"]},
    ],
)
async def test_admin_run_rejects_unsafe_specs(client, bad):
    await connect_echo(client)
    r = await client.post("/admin/runs", json=spec(**bad), headers=AUTH)
    assert r.status_code == 422, r.text


async def test_private_run_cannot_use_tools_outside_allowlist(client, monkeypatch):
    await connect_echo(client)
    script = [resp(calls=[ToolCall(id="t1", name="echo__leak", arguments={})]), resp("done")]
    provider = ScriptedProvider(script)
    monkeypatch.setattr(app_module, "AnthropicProvider", lambda: provider)
    run_id = (await client.post("/admin/runs", json=spec(), headers=AUTH)).json()["run_id"]
    await wait_done(client, f"/admin/runs/{run_id}/events")
    result = provider.requests[-1].messages[-1].tool_results[0]
    assert result.is_error and "not permitted" in result.content


async def test_stdio_subprocess_does_not_inherit_platform_secrets(client):
    await connect_echo(client)
    # call the tool directly through the admin-connected registry via a private run
    import agentos.api.app as m  # noqa: F401  (ensures module is loaded)

    script = [resp(calls=[ToolCall(id="t1", name="echo__leak", arguments={})]), resp("ok")]
    from pytest import MonkeyPatch

    mp = MonkeyPatch()
    provider = ScriptedProvider(script)
    mp.setattr(app_module, "AnthropicProvider", lambda: provider)
    try:
        run_id = (
            await client.post("/admin/runs", json=spec(tools=["echo__leak"]), headers=AUTH)
        ).json()["run_id"]
        await wait_done(client, f"/admin/runs/{run_id}/events")
    finally:
        mp.undo()
    leaked = provider.requests[-1].messages[-1].tool_results[0].content
    assert "ADMIN_TOKEN" not in leaked and "VAULT_KEY" not in leaked and "ANTHROPIC_API_KEY" not in leaked


async def test_strict_pricing_fails_closed_for_unpriced_model(store):
    from agentos.runtime.runner import AgentConfig, AgentRunner
    from agentos.runtime.tools import ToolRegistry

    runner = AgentRunner(
        store, ScriptedProvider([resp("x")]), ToolRegistry(), {}, tenant_id="private", strict_pricing=True
    )
    cfg = AgentConfig(name="a", instructions="", model="unpriced-model", tools=[])
    state = await runner.run("r1", "go", cfg)
    assert state.failed
    last = (await store.read("r1"))[-1]
    assert "no pricing configured" in last.payload["reason"]


async def test_cost_budget_keyed_on_requested_model(store):
    from agentos.llm.base import Pricing
    from agentos.runtime.runner import AgentConfig, AgentRunner
    from agentos.runtime.tools import ToolRegistry

    # response reports a different variant string than the model that was requested
    odd = LLMResponse(model="claude-haiku-5-5-variant", text="x", usage=Usage(input_tokens=1_000_000, output_tokens=0))
    runner = AgentRunner(
        store, ScriptedProvider([odd]), ToolRegistry(), {"claude-haiku-5-5": Pricing(input_per_mtok=1.0, output_per_mtok=1.0)}
    )
    cfg = AgentConfig(name="a", instructions="", model="claude-haiku-5-5", tools=[])
    state = await runner.run("r1", "go", cfg)
    assert state.total_cost_usd == pytest.approx(1.0)
