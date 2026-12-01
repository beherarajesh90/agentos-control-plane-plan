"""S4: audit view and the approvals inbox query."""

import hashlib

import httpx
import pytest
from cryptography.fernet import Fernet

from agentos.api.app import create_app
from agentos.events.schema import EventType

E = EventType
AUTH = {"Authorization": "Bearer t0ken"}


@pytest.fixture
async def client(store, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield c


async def seed(store):
    P = dict(tenant_id="private")
    await store.append("root", E.RUN_STARTED, {"goal": "g"}, agent_id="boss", **P)
    await store.append("root", E.STEP_STARTED, {"step": 1}, agent_id="boss", **P)
    await store.append("root", E.TOOL_CALLED, {"call": {"id": "c1", "name": "fs__read", "arguments": {}}}, agent_id="boss", **P)
    await store.append(
        "root", E.TOOL_RESULT,
        {"tool_call_id": "c1", "name": "fs__read", "content": "secret file contents", "is_error": False, "flags": ["role-hijack"]},
        agent_id="boss", **P,
    )
    await store.append("root.aaaa1111", E.RUN_STARTED, {"goal": "sub"}, agent_id="worker", **P)
    await store.append("root.aaaa1111", E.RUN_COMPLETED, {"text": "ok"}, agent_id="worker", **P)
    await store.append("demo1", E.RUN_STARTED, {"goal": "public"}, agent_id="demo-agent", tenant_id="demo")


async def test_audit_requires_the_admin_token(client):
    assert (await client.get("/admin/audit")).status_code == 401
    assert (await client.get("/admin/approvals")).status_code == 401


async def test_audit_default_types_skip_noise_and_other_tenants(client, store):
    await seed(store)
    items = (await client.get("/admin/audit", headers=AUTH)).json()["items"]
    kinds = [i["type"] for i in items]
    assert "StepStarted" not in kinds and "LLMCalled" not in kinds  # chatter is not audit
    assert {i["run_id"] for i in items} == {"root", "root.aaaa1111"}  # demo tenant never appears


async def test_tool_output_is_summarized_unless_requested(client, store):
    await seed(store)
    r = (await client.get("/admin/audit?types=ToolResult", headers=AUTH)).json()["items"][0]
    assert "content" not in r["payload"]
    text = "secret file contents"
    assert r["payload"]["content_summary"] == {"size": len(text), "sha256": hashlib.sha256(text.encode()).hexdigest()}
    assert r["payload"]["flags"] == ["role-hijack"]
    full = (await client.get("/admin/audit?types=ToolResult&include_content=true", headers=AUTH)).json()["items"][0]
    assert full["payload"]["content"] == text


async def test_run_tree_filter_and_type_filter(client, store):
    await seed(store)
    tree = (await client.get("/admin/audit?run_id=root", headers=AUTH)).json()["items"]
    assert {i["run_id"] for i in tree} == {"root", "root.aaaa1111"}
    child = (await client.get("/admin/audit?run_id=root.aaaa1111", headers=AUTH)).json()["items"]
    assert {i["run_id"] for i in child} == {"root.aaaa1111"}
    done = (await client.get("/admin/audit?types=RunCompleted", headers=AUTH)).json()["items"]
    assert [i["type"] for i in done] == ["RunCompleted"]
    assert (await client.get("/admin/audit?types=Nonsense", headers=AUTH)).status_code == 422


async def test_cursor_paging_returns_every_row_once(client, store):
    await seed(store)
    seen, after = [], 0
    for _ in range(10):
        page = (await client.get(f"/admin/audit?limit=2&after_id={after}", headers=AUTH)).json()
        seen += [i["id"] for i in page["items"]]
        if page["next_after_id"] is None:
            break
        after = page["next_after_id"]
    full = [i["id"] for i in (await client.get("/admin/audit?limit=500", headers=AUTH)).json()["items"]]
    assert seen == full and len(set(seen)) == len(seen)


async def test_jsonl_export(client, store):
    import json

    await seed(store)
    r = await client.get("/admin/audit?format=jsonl", headers=AUTH)
    lines = [json.loads(x) for x in r.text.splitlines()]
    assert lines and all({"id", "ts", "run_id", "type", "payload"} <= set(x) for x in lines)


async def test_inbox_lists_pending_with_context_and_drops_decided(client, store):
    P = dict(tenant_id="private")
    await store.append("root", E.RUN_STARTED, {"goal": "g"}, agent_id="boss", **P)
    req = await store.append(
        "root.aaaa1111", E.RUN_STARTED, {"goal": "g"}, agent_id="worker", **P
    )
    a = await store.append(
        "root.aaaa1111", E.APPROVAL_REQUESTED,
        {
            "tool_call_id": "c1",
            "call": {"id": "c1", "name": "fs__write_file", "arguments": {"path": "x"}},
            "policy": {"action": "require", "rule": None, "source": "default"},
            "expires_at": "2099-01-01T00:00:00+00:00",
            "context": {"recent_flags": ["role-hijack"]},
        },
        agent_id="worker", **P,
    )
    inbox = (await client.get("/admin/approvals", headers=AUTH)).json()
    assert len(inbox) == 1
    item = inbox[0]
    assert item["approval_id"] == a.event_id and item["root_run_id"] == "root" and item["tool"] == "fs__write_file"
    assert item["recent_flags"] == ["role-hijack"] and item["arguments"] == {"path": "x"}
    await store.append(
        "root.aaaa1111", E.APPROVAL_REJECTED, {"approval_id": a.event_id, "decided_by": "admin"}, **P
    )
    assert (await client.get("/admin/approvals", headers=AUTH)).json() == []
