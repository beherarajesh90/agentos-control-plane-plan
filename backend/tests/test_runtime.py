import asyncio

import pytest

from agentos.events.schema import EventType
from agentos.events.store import EventStore
from agentos.llm.base import LLMResponse, Pricing, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider
from agentos.runtime.runner import AgentConfig, AgentRunner, rebuild
from agentos.runtime.tools import Tool, ToolRegistry


@pytest.fixture
async def store(tmp_path):
    s = EventStore(f"sqlite+aiosqlite:///{tmp_path / 'events.db'}")
    await s.init()
    yield s
    await s.close()


def cfg(**kw):
    base = dict(name="toy", instructions="be brief", model="m", tools=["add"])
    return AgentConfig(**{**base, **kw})


def add_tool():
    return Tool(
        "add",
        "add two ints",
        lambda a: a["a"] + a["b"],
        {"type": "object", "properties": {"a": {}, "b": {}}},
    )


def reg(*tools):
    r = ToolRegistry()
    for t in tools:
        r.register(t)
    return r


def resp(text="", calls=(), tokens=10):
    return LLMResponse(
        model="m",
        text=text,
        tool_calls=list(calls),
        usage=Usage(input_tokens=tokens, output_tokens=tokens),
        stop_reason="tool_use" if calls else "end_turn",
    )


def call(id, a, b):
    return ToolCall(id=id, name="add", arguments={"a": a, "b": b})


async def types(store, run_id):
    return [e.type for e in await store.read(run_id)]


async def test_run_with_tool_completes_and_logs_events(store):
    provider = ScriptedProvider([resp(calls=[call("t1", 2, 3)]), resp("answer is 5")])
    runner = AgentRunner(store, provider, reg(add_tool()))
    state = await runner.run("r1", "2+3?", cfg())
    assert state.finished and not state.failed
    assert state.final_text == "answer is 5"
    assert await types(store, "r1") == [
        EventType.RUN_STARTED,
        EventType.STEP_STARTED,
        EventType.LLM_CALLED,
        EventType.TOOL_CALLED,
        EventType.TOOL_RESULT,
        EventType.STEP_STARTED,
        EventType.LLM_CALLED,
        EventType.RUN_COMPLETED,
    ]
    # the tool result is fed back to the model on step 2
    last_req = provider.requests[-1]
    assert last_req.messages[-1].tool_results[0].content == "5"


async def test_seq_is_gapless_and_causality_linked(store):
    runner = AgentRunner(store, ScriptedProvider([resp(calls=[call("t1", 1, 1)]), resp("2")]), reg(add_tool()))
    await runner.run("r1", "go", cfg())
    events = await store.read("r1")
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    by_type = {e.type: e for e in events}
    llm = [e for e in events if e.type is EventType.LLM_CALLED][0]
    assert by_type[EventType.TOOL_CALLED].parent_id == llm.event_id
    assert by_type[EventType.TOOL_RESULT].parent_id == by_type[EventType.TOOL_CALLED].event_id


async def test_unpermitted_and_unknown_tools_return_errors_not_crashes(store):
    other = Tool("secret", "nope", lambda a: "leak")
    provider = ScriptedProvider(
        [
            resp(calls=[ToolCall(id="t1", name="secret", arguments={})]),
            resp("ok"),
        ]
    )
    runner = AgentRunner(store, provider, reg(add_tool(), other))
    state = await runner.run("r1", "go", cfg())
    assert not state.failed
    result = provider.requests[-1].messages[-1].tool_results[0]
    assert result.is_error and "not permitted" in result.content


async def test_tool_exception_is_returned_to_model(store):
    boom = Tool("add", "add", lambda a: 1 / 0)
    provider = ScriptedProvider([resp(calls=[call("t1", 1, 1)]), resp("recovered")])
    state = await AgentRunner(store, provider, reg(boom)).run("r1", "go", cfg())
    assert not state.failed
    assert provider.requests[-1].messages[-1].tool_results[0].is_error


async def test_loop_detection_fails_run(store):
    provider = ScriptedProvider([resp(calls=[call(f"t{i}", 1, 1)]) for i in range(5)])
    state = await AgentRunner(store, provider, reg(add_tool())).run("r1", "go", cfg(loop_threshold=3))
    assert state.failed
    assert EventType.LOOP_DETECTED in await types(store, "r1")


async def test_step_budget(store):
    provider = ScriptedProvider([resp(calls=[call(f"t{i}", i, i)]) for i in range(10)])
    state = await AgentRunner(store, provider, reg(add_tool())).run("r1", "go", cfg(max_steps=2))
    assert state.failed
    assert EventType.BUDGET_EXCEEDED in await types(store, "r1")


async def test_cost_budget_uses_pricing(store):
    provider = ScriptedProvider([resp(calls=[call("t1", 1, 1)], tokens=1_000_000), resp("x")])
    runner = AgentRunner(store, provider, reg(add_tool()), {"m": Pricing(input_per_mtok=1.0, output_per_mtok=1.0)})
    state = await runner.run("r1", "go", cfg(max_cost_usd=1.0))
    assert state.failed and state.total_cost_usd == pytest.approx(2.0)


async def test_resume_after_crash_between_tool_call_and_result(store):
    class Crash(BaseException):
        pass

    def crash(_):
        raise Crash()

    provider = ScriptedProvider([resp(calls=[call("t1", 2, 3)])])
    with pytest.raises(Crash):
        await AgentRunner(store, provider, reg(Tool("add", "add", crash))).run("r1", "go", cfg())
    assert (await types(store, "r1"))[-1] is EventType.TOOL_CALLED

    # a fresh runner (new process) resumes from the log alone
    provider2 = ScriptedProvider([resp("5")])
    state = await AgentRunner(store, provider2, reg(add_tool())).run("r1")
    assert state.finished and not state.failed and state.final_text == "5"
    assert provider2.requests[0].messages[-1].tool_results[0].content == "5"
    assert (await types(store, "r1")).count(EventType.TOOL_CALLED) == 1  # not re-announced


async def test_resume_finished_run_is_noop(store):
    runner = AgentRunner(store, ScriptedProvider([resp("done")]), reg(add_tool()))
    await runner.run("r1", "go", cfg())
    n = len(await store.read("r1"))
    await AgentRunner(store, ScriptedProvider([]), reg(add_tool())).run("r1")
    assert len(await store.read("r1")) == n


async def test_rebuild_matches_live_state(store):
    runner = AgentRunner(store, ScriptedProvider([resp(calls=[call("t1", 1, 2)]), resp("3")]), reg(add_tool()))
    live = await runner.run("r1", "go", cfg())
    rebuilt = rebuild(await store.read("r1"))
    assert rebuilt.messages == live.messages
    assert rebuilt.total_tokens == live.total_tokens


async def test_subscribe_replays_then_streams(store):
    await store.append("r1", EventType.RUN_STARTED, {})
    seen = []

    async def consume():
        async for e in store.subscribe("r1"):
            seen.append(e.seq)
            if len(seen) == 3:
                return

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    await store.append("r1", EventType.STEP_STARTED, {})
    await store.append("r1", EventType.RUN_COMPLETED, {})
    await asyncio.wait_for(task, 2)
    assert seen == [1, 2, 3]
