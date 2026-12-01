import asyncio
from types import SimpleNamespace as NS

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from agentos.events.schema import EventType
from agentos.events.store import Conflict, RunClosed
from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.openai_compat import from_openai_response
from agentos.llm.providers import ScriptedProvider
from agentos.mcp.manager import McpManager
from agentos.mcp.server import build_platform_server
from agentos.orchestrator.supervisor import RunSupervisor
from agentos.runtime.runner import AgentConfig, AgentRunner
from agentos.runtime.tools import Tool, ToolRegistry

E = EventType


# ---- store guards ---------------------------------------------------------------------------


async def test_nothing_can_follow_a_terminal_event(store):
    await store.append("r", E.RUN_STARTED, {})
    await store.append("r", E.RUN_CANCELLED, {})
    for t in (E.STEP_STARTED, E.RUN_FAILED, E.RUN_COMPLETED):
        with pytest.raises(RunClosed):
            await store.append("r", t, {})
    assert len(await store.read("r")) == 2


async def test_precondition_conflict_raises(store):
    await store.append("r", E.RUN_STARTED, {})

    def no_decision_yet(events):
        if any(e.type is E.APPROVAL_GRANTED for e in events):
            raise Conflict("already decided")

    await store.append("r", E.APPROVAL_GRANTED, {}, precondition=no_decision_yet)
    with pytest.raises(Conflict):
        await store.append("r", E.APPROVAL_GRANTED, {}, precondition=no_decision_yet)


async def test_concurrent_guarded_appends_produce_exactly_one_event(store):
    await store.append("r", E.RUN_STARTED, {})

    def no_decision_yet(events):
        if any(e.type is E.APPROVAL_GRANTED for e in events):
            raise Conflict("already decided")

    results = await asyncio.gather(
        *[store.append("r", E.APPROVAL_GRANTED, {"n": i}, precondition=no_decision_yet) for i in range(5)],
        return_exceptions=True,
    )
    assert sum(1 for r in results if not isinstance(r, Exception)) == 1
    assert all(isinstance(r, Conflict) for r in results if isinstance(r, Exception))
    assert [e.seq for e in await store.read("r")] == [1, 2]


async def test_last_event_query_and_roots_only_listing(store):
    await store.append("root", E.RUN_STARTED, {}, tenant_id="private")
    await store.append("root.ab12cd34", E.RUN_STARTED, {}, tenant_id="private")
    await store.append("root.ab12cd34", E.RUN_COMPLETED, {}, tenant_id="private")
    await store.append("other", E.RUN_STARTED, {}, tenant_id="demo")

    assert (await store.last_event("root.ab12cd34")).type is E.RUN_COMPLETED
    assert await store.last_event("missing") is None
    assert [r["run_id"] for r in await store.list_runs("private")] == ["root"]
    assert len(await store.list_runs("private", roots_only=False)) == 2

    tree = await store.query("private", run_prefix="root")
    assert [e.run_id for _, e in tree] == ["root", "root.ab12cd34", "root.ab12cd34"]
    assert await store.query("demo", run_prefix="root") == []  # tenant isolation
    cursor = tree[0][0]
    rest = await store.query("private", run_prefix="root", after_id=cursor)
    assert len(rest) == 2
    only = await store.query("private", types=[E.RUN_COMPLETED])
    assert [e.type for _, e in only] == [E.RUN_COMPLETED]


async def test_get_run_reports_cancelled_not_completed(store):
    await store.append("r", E.RUN_STARTED, {}, tenant_id="demo")
    await store.append("r", E.RUN_CANCELLED, {"reason": "user"}, tenant_id="demo")
    from mcp import Client

    async with Client(build_platform_server(store, lambda g: "x")) as c:
        got = (await c.call_tool("get_run", {"run_id": "r"})).structured_content
    assert got["status"] == "cancelled"


# ---- supervisor -----------------------------------------------------------------------------


class FakeRunner:
    def __init__(self, log, gate):
        self.log, self.gate = log, gate

    async def run(self, run_id, goal=None, config=None):
        self.log.append(run_id)
        if len(self.log) == 1:
            await self.gate.wait()  # first pass is "busy" while a wake-up arrives


async def test_wake_while_running_causes_another_pass(store):
    log, gate = [], asyncio.Event()
    sup = RunSupervisor(store, lambda tenant, model: FakeRunner(log, gate))
    sup.ensure_running("r1", "private")
    await asyncio.sleep(0.05)
    sup.ensure_running("r1", "private")  # arrives while the first pass is still running
    assert list(sup.active) == ["r1"]  # still exactly one task for the run
    gate.set()
    await asyncio.wait_for(sup.active["r1"], 2) if "r1" in sup.active else None
    assert log == ["r1", "r1"]
    assert sup.active == {}


async def test_one_task_per_run_and_root_count_ignores_children(store):
    gate = asyncio.Event()

    class Hold:
        async def run(self, *a, **k):
            await gate.wait()

    sup = RunSupervisor(store, lambda t, m: Hold())
    sup.ensure_running("root", "private")
    sup.ensure_running("root.aaaa1111", "private")
    assert sup.root_count == 1 and len(sup.active) == 2
    await sup.shutdown()
    assert sup.active == {}


async def test_shutdown_appends_nothing_so_runs_resume_after_restart(store):
    started = asyncio.Event()

    class Blocking:
        name = "blocking"

        async def complete(self, request):
            started.set()
            await asyncio.Event().wait()  # never returns

    cfg = AgentConfig(name="a", instructions="", model="m", tools=[])
    sup = RunSupervisor(store, lambda t, m: AgentRunner(store, Blocking(), ToolRegistry(), tenant_id="demo"))
    sup.ensure_running("r1", "demo", "go", cfg)
    await asyncio.wait_for(started.wait(), 2)
    before = [e.type for e in await store.read("r1")]
    await sup.shutdown()
    after = [e.type for e in await store.read("r1")]
    assert before == after and not any(t in (E.RUN_CANCELLED, E.RUN_FAILED) for t in after)
    assert "r1" in await store.unfinished_runs()


async def test_resume_unfinished_only_resumes_allowed_tenants(store):
    ran = []

    class Rec:
        async def run(self, run_id, goal=None, config=None):
            ran.append(run_id)

    await store.append("a", E.RUN_STARTED, {"agent": {"model": "m"}}, tenant_id="demo")
    await store.append("b", E.RUN_STARTED, {"agent": {"model": "m"}}, tenant_id="private")
    sup = RunSupervisor(store, lambda t, m: Rec())
    await sup.resume_unfinished({"demo"})
    await asyncio.sleep(0.05)
    assert ran == ["a"]


# ---- tool-call ids repeat across turns ------------------------------------------------------


def llm(calls=(), text=""):
    return LLMResponse(
        model="m", text=text, tool_calls=list(calls), usage=Usage(input_tokens=1, output_tokens=1)
    )


async def test_same_tool_call_id_reused_across_turns_is_announced_and_executed(store):
    seen = []
    reg = ToolRegistry()
    reg.register(Tool("add", "add", lambda a: seen.append(a) or a["n"]))
    provider = ScriptedProvider(
        [
            llm([ToolCall(id="call-1", name="add", arguments={"n": 1})]),
            llm([ToolCall(id="call-1", name="add", arguments={"n": 2})]),  # same id, next turn
            llm(text="done"),
        ]
    )
    cfg = AgentConfig(name="a", instructions="", model="m", tools=["add"])
    state = await AgentRunner(store, provider, reg).run("r1", "go", cfg)
    assert not state.failed
    events = await store.read("r1")
    assert [e.type for e in events].count(E.TOOL_CALLED) == 2
    assert seen == [{"n": 1}, {"n": 2}]


def tc(id, name="t", args="{}"):
    return NS(id=id, function=NS(name=name, arguments=args))


def oa_response(calls):
    msg = NS(content="", tool_calls=calls)
    return NS(model="m", choices=[NS(message=msg, finish_reason="tool_calls")], usage=NS(prompt_tokens=1, completion_tokens=1))


def test_openai_compat_synthesizes_missing_and_duplicate_ids_within_a_response():
    r = from_openai_response(oa_response([tc("dup"), tc("dup"), tc(None), tc("ok")]), "m")
    ids = [c.id for c in r.tool_calls]
    assert len(set(ids)) == 4 and ids[0] == "dup" and ids[3] == "ok"


# ---- MCP tool hints ---------------------------------------------------------------------------


async def test_mcp_annotations_become_tool_meta_and_missing_means_unknown():
    srv = MCPServer("hints")

    @srv.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    def look() -> str:
        """read only"""
        return "x"

    @srv.tool()
    def poke() -> str:
        """no hints"""
        return "x"

    m = McpManager(ToolRegistry())
    await m.add_server("h", srv)
    try:
        assert m.registry.get("h__look").meta.read_only is True
        assert m.registry.get("h__look").meta.destructive is False
        assert m.registry.get("h__poke").meta.read_only is None
    finally:
        await m.aclose()


async def test_event_timestamps_are_timezone_aware_on_every_read_path(store):
    live = await store.append("r", E.RUN_STARTED, {})  # as published to subscribers
    stored = (await store.read("r"))[0]  # as read back (SQLite drops tzinfo on read)
    assert live.ts.tzinfo is not None and stored.ts.tzinfo is not None
    assert stored.ts - live.ts == (stored.ts - live.ts) * 0  # same instant, not shifted by an offset
