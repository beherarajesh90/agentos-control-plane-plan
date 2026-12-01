import httpx
import pytest
from cryptography.fernet import Fernet

from agentos.api.app import create_app
from agentos.events.schema import EventType
from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider
from agentos.runtime.call_inspector import reconstruct_call
from agentos.runtime.runner import AgentConfig, AgentRunner
from agentos.runtime.tools import Tool, ToolRegistry

E = EventType


def llm(calls=(), text="", model="m"):
    return LLMResponse(
        model=model, text=text, tool_calls=list(calls), usage=Usage(input_tokens=7, output_tokens=3),
        provider_blocks=[{"type": "thinking", "thinking": "hm", "signature": "s"}] if model.startswith("claude") else None,
    )


async def run_two_calls(store, model):
    reg = ToolRegistry()
    reg.register(Tool("add", "add two", lambda a: a["a"] + a["b"], {"type": "object", "properties": {"a": {}, "b": {}}}))
    provider = ScriptedProvider([llm([ToolCall(id="t1", name="add", arguments={"a": 1, "b": 2})], model=model), llm(text="3", model=model)])
    cfg = AgentConfig(name="calc", instructions="be brief", model=model, tools=["add"], effort="low" if model.startswith("claude") else None)
    await AgentRunner(store, provider, reg).run("r", "add them", cfg)
    events = await store.read("r")
    return events, [e for e in events if e.type is E.LLM_CALLED]


async def test_first_call_contains_only_the_goal_and_the_tool_schemas(store):
    events, calls = await run_two_calls(store, "some/free-model")
    d = reconstruct_call(events, calls[0].event_id)
    assert d["request"]["system"] == "be brief"
    assert [m["role"] for m in d["request"]["messages"]] == ["user"]
    assert d["request"]["messages"][0]["text"] == "add them"
    assert d["request"]["tools"][0]["name"] == "add"
    assert d["response"]["tool_calls"][0]["name"] == "add"
    assert d["latency_ms"] is not None and d["latency_ms"] >= 0


async def test_second_call_includes_the_tool_round_trip_and_inherits_tool_specs(store):
    events, calls = await run_two_calls(store, "some/free-model")
    d = reconstruct_call(events, calls[1].event_id)
    roles = [m["role"] for m in d["request"]["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert d["request"]["messages"][1]["tool_calls"][0]["name"] == "add"
    assert "3" in d["request"]["messages"][2]["tool_results"][0]["content"]
    assert d["request"]["tools"][0]["name"] == "add"  # snapshot only on the first call; carried forward
    assert "tool_specs" not in calls[1].payload["request"]


async def test_wire_format_is_openai_style_for_non_claude_models(store):
    events, calls = await run_two_calls(store, "openrouter/free")
    wire = reconstruct_call(events, calls[1].event_id)["wire"]
    assert wire["format"] == "openai-compatible"
    msgs = wire["body"]["messages"]
    assert msgs[0] == {"role": "system", "content": "be brief"}
    assert msgs[2]["tool_calls"][0]["function"]["name"] == "add"
    assert msgs[3]["role"] == "tool" and msgs[3]["tool_call_id"] == "t1"
    assert wire["body"]["tools"][0]["type"] == "function"


async def test_wire_format_is_anthropic_for_claude_and_replays_thinking_blocks(store):
    events, calls = await run_two_calls(store, "claude-haiku-5-5")
    wire = reconstruct_call(events, calls[1].event_id)["wire"]
    assert wire["format"] == "anthropic" and wire["endpoint"] == "POST /v1/messages"
    body = wire["body"]
    assert "temperature" not in body and body["output_config"] == {"effort": "low"} and body["system"] == "be brief"
    assistant = body["messages"][1]
    assert assistant["content"][0]["type"] == "thinking" and assistant["content"][0]["signature"] == "s"
    assert body["tools"][0]["input_schema"]["type"] == "object"


async def test_unknown_or_non_llm_event_raises(store):
    events, _ = await run_two_calls(store, "m")
    with pytest.raises(KeyError):
        reconstruct_call(events, "nope")
    with pytest.raises(KeyError):
        reconstruct_call(events, events[0].event_id)  # RunStarted is not an LLM call


async def test_endpoints_enforce_tenancy_and_token(store, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t0ken")
    monkeypatch.setenv("VAULT_KEY", Fernet.generate_key().decode())
    app = create_app(store)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            rid = (await c.post("/runs", json={"goal": "go"})).json()["run_id"]
            for _ in range(100):
                evs = (await c.get(f"/runs/{rid}/events")).json()
                if evs and evs[-1]["type"] == "RunCompleted":
                    break
                import asyncio
                await asyncio.sleep(0.05)
            llm_id = next(e["event_id"] for e in evs if e["type"] == "LLMCalled")
            pub = await c.get(f"/runs/{rid}/calls/{llm_id}")
            assert pub.status_code == 200 and pub.json()["request"]["messages"][0]["role"] == "user"
            assert (await c.get(f"/runs/{rid}/calls/nope")).status_code == 404
            # a demo run is not readable through the admin route, which also needs the token
            assert (await c.get(f"/admin/runs/{rid}/calls/{llm_id}")).status_code == 401
            ok = {"Authorization": "Bearer t0ken"}
            assert (await c.get(f"/admin/runs/{rid}/calls/{llm_id}", headers=ok)).status_code == 404
