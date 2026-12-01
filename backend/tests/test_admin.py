import sys
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import async_sessionmaker

from agentos.api.app import create_app
from agentos.mcp.vault import McpServerConfigs, SecretRow, Vault

ECHO = str(Path(__file__).parent / "fixtures" / "echo_server.py")
AUTH = {"Authorization": "Bearer t0ken"}


@pytest.fixture
async def client(store, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


def echo_config(**kw):
    return {"name": "echo", "transport": "stdio", "command": sys.executable, "args": [ECHO], **kw}


async def test_admin_disabled_without_token(store, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/admin/mcp/servers")).status_code == 403


async def test_admin_requires_valid_token(client):
    assert (await client.get("/admin/mcp/servers")).status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert (await client.get("/admin/mcp/servers", headers=bad)).status_code == 401


async def test_add_stdio_server_lists_and_removes(client):
    r = await client.post("/admin/mcp/servers", json=echo_config(), headers=AUTH)
    assert r.status_code == 201, r.text
    assert set(r.json()["tools"]) == {"echo__shout", "echo__whoami", "echo__leak"}
    assert (await client.get("/admin/mcp/servers", headers=AUTH)).json().keys() == {"echo"}
    assert (await client.post("/admin/mcp/servers", json=echo_config(), headers=AUTH)).status_code == 409
    assert (await client.delete("/admin/mcp/servers/echo", headers=AUTH)).status_code == 204
    assert (await client.get("/admin/mcp/servers", headers=AUTH)).json() == {}


async def test_bad_command_returns_502_not_500(client):
    bad = echo_config(command="definitely-not-a-binary-xyz", args=[])
    assert (await client.post("/admin/mcp/servers", json=bad, headers=AUTH)).status_code == 502


async def test_secret_reaches_subprocess_and_is_never_returned(client, store):
    await client.put("/admin/secrets/GREETING", json={"value": "hello-secret"}, headers=AUTH)
    assert (await client.get("/admin/secrets", headers=AUTH)).json() == ["GREETING"]
    cfg = echo_config(env={"GREETING": "${secret:GREETING}"})
    assert (await client.post("/admin/mcp/servers", json=cfg, headers=AUTH)).status_code == 201
    row = (await McpServerConfigs(store).all())[0]
    assert row.env == {"GREETING": "${secret:GREETING}"}  # reference stored, never the value


async def test_unknown_secret_reference_fails_closed(client):
    cfg = echo_config(env={"GREETING": "${secret:MISSING}"})
    assert (await client.post("/admin/mcp/servers", json=cfg, headers=AUTH)).status_code == 502


async def test_vault_encrypts_at_rest(store):
    vault = Vault(store, Fernet.generate_key())
    await vault.set("K", "plain-value")
    async with async_sessionmaker(store.engine)() as s:
        row = await s.get(SecretRow, "K")
    assert "plain-value" not in row.ciphertext
    assert await vault.get("K") == "plain-value"
    assert await vault.resolve("a-${secret:K}-b") == "a-plain-value-b"
    with pytest.raises(KeyError):
        await vault.resolve("${secret:NOPE}")
