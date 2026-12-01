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


@pytest.fixture
async def client(store, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-not-real")
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


def body(model="openrouter/free"):
    return {
        "goal": "shout hi",
        "agent": {"name": "r", "instructions": "x", "model": model, "tools": ["echo__shout"], "policy": {"rules": [{"match": "echo__*", "action": "allow"}]}},
    }


async def connect_echo(client):
    cfg = {"name": "echo", "transport": "stdio", "command": sys.executable, "args": [ECHO]}
    assert (await client.post("/admin/mcp/servers", json=cfg, headers=AUTH)).status_code == 201


async def test_openrouter_model_needs_openrouter_key_not_anthropic_key(client, monkeypatch):
    await connect_echo(client)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    r = await client.post("/admin/runs", json=body(), headers=AUTH)
    assert r.status_code == 503 and "OPENROUTER_API_KEY" in r.text
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(
        app_module,
        "OpenAICompatProvider",
        lambda: ScriptedProvider(
            [
                LLMResponse(
                    model="vendor/some-free-model",  # router reports the model it picked
                    tool_calls=[ToolCall(id="t1", name="echo__shout", arguments={"text": "hi"})],
                    usage=Usage(input_tokens=5, output_tokens=5),
                ),
                LLMResponse(model="vendor/some-free-model", text="HI", usage=Usage(input_tokens=5, output_tokens=5)),
            ]
        ),
    )
    r = await client.post("/admin/runs", json=body(), headers=AUTH)
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    import asyncio

    evs = []
    for _ in range(100):
        evs = (await client.get(f"/admin/runs/{run_id}/events", headers=AUTH)).json()
        if evs and evs[-1]["type"] in ("RunCompleted", "RunFailed"):
            break
        await asyncio.sleep(0.05)
    assert evs[-1]["type"] == "RunCompleted"
    assert evs[-1]["payload"]["text"] == "HI"


async def test_claude_model_still_needs_anthropic_key(client):
    await connect_echo(client)
    r = await client.post("/admin/runs", json=body("claude-haiku-5-5"), headers=AUTH)
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.text
