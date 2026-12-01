import httpx
import pytest

from agentos.api.app import create_app

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "0"},
    },
}
HDR = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
async def make_client(store):
    app = create_app(store)
    async with app.router.lifespan_context(app):
        yield lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost")


async def test_mcp_mount_disabled_without_admin_token(make_client, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    async with make_client() as c:
        assert (await c.post("/mcp/", json=INIT, headers=HDR)).status_code == 403


async def test_mcp_mount_rejects_bad_token(make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    async with make_client() as c:
        r = await c.post("/mcp/", json=INIT, headers={**HDR, "Authorization": "Bearer nope"})
        assert r.status_code == 401


async def test_mcp_mount_accepts_valid_token(make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    async with make_client() as c:
        r = await c.post("/mcp/", json=INIT, headers={**HDR, "Authorization": "Bearer t0ken"})
        assert r.status_code == 200, r.text
        assert "agentos" in r.text
