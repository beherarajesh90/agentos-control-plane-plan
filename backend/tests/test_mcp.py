import pytest
from mcp.server.mcpserver import MCPServer

from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider
from agentos.mcp.manager import MAX_OUTPUT_CHARS, McpManager
from agentos.runtime.runner import AgentConfig, AgentRunner
from agentos.runtime.tools import ToolRegistry


def make_server() -> MCPServer:
    srv = MCPServer("calc")

    @srv.tool()
    def add(a: int, b: int) -> int:
        """Add two ints"""
        return a + b

    @srv.tool()
    def boom() -> str:
        """Always fails"""
        raise ValueError("bad")

    @srv.tool()
    def big() -> str:
        """Huge output"""
        return "x" * (MAX_OUTPUT_CHARS + 500)

    return srv


@pytest.fixture
async def mgr():
    m = McpManager(ToolRegistry())
    yield m
    await m.aclose()


def call(id, name, **args):
    return ToolCall(id=id, name=name, arguments=args)


def resp(text="", calls=()):
    return LLMResponse(
        model="m", text=text, tool_calls=list(calls), usage=Usage(input_tokens=1, output_tokens=1)
    )


async def test_discovers_and_namespaces_tools(mgr):
    names = await mgr.add_server("calc", make_server())
    assert set(names) == {"calc__add", "calc__boom", "calc__big"}
    spec = mgr.registry.get("calc__add").spec()
    assert spec.input_schema["required"] == ["a", "b"]


async def test_bad_or_duplicate_server_names_rejected(mgr):
    with pytest.raises(ValueError):
        await mgr.add_server("bad__name", make_server())
    await mgr.add_server("calc", make_server())
    with pytest.raises(ValueError):
        await mgr.add_server("calc", make_server())


async def test_agent_uses_mcp_tool_via_allowlist(mgr, store):
    await mgr.add_server("calc", make_server())
    provider = ScriptedProvider([resp(calls=[call("t1", "calc__add", a=2, b=3)]), resp("5")])
    cfg = AgentConfig(name="a", instructions="", model="m", tools=["calc__add"])
    state = await AgentRunner(store, provider, mgr.registry).run("r1", "go", cfg)
    assert not state.failed
    assert provider.requests[-1].messages[-1].tool_results[0].content == "5"
    assert [t.name for t in provider.requests[0].tools] == ["calc__add"]  # only granted tool visible


async def test_allowlist_blocks_other_mcp_tools(mgr, store):
    await mgr.add_server("calc", make_server())
    provider = ScriptedProvider([resp(calls=[call("t1", "calc__boom")]), resp("ok")])
    cfg = AgentConfig(name="a", instructions="", model="m", tools=["calc__add"])
    await AgentRunner(store, provider, mgr.registry).run("r1", "go", cfg)
    result = provider.requests[-1].messages[-1].tool_results[0]
    assert result.is_error and "not permitted" in result.content


async def test_glob_allowlist_grants_whole_server(mgr, store):
    await mgr.add_server("calc", make_server())
    provider = ScriptedProvider([resp("done")])
    cfg = AgentConfig(name="a", instructions="", model="m", tools=["calc__*"])
    await AgentRunner(store, provider, mgr.registry).run("r1", "go", cfg)
    assert len(provider.requests[0].tools) == 3


async def test_mcp_tool_error_becomes_error_result(mgr, store):
    await mgr.add_server("calc", make_server())
    provider = ScriptedProvider([resp(calls=[call("t1", "calc__boom")]), resp("ok")])
    cfg = AgentConfig(name="a", instructions="", model="m", tools=["calc__*"])
    state = await AgentRunner(store, provider, mgr.registry).run("r1", "go", cfg)
    assert not state.failed
    assert provider.requests[-1].messages[-1].tool_results[0].is_error


async def test_output_is_truncated(mgr):
    await mgr.add_server("calc", make_server())
    out = await mgr.registry.get("calc__big").call({})
    assert len(out) < MAX_OUTPUT_CHARS + 100 and "truncated" in out


async def test_remove_server_unregisters_tools(mgr):
    await mgr.add_server("calc", make_server())
    await mgr.remove_server("calc")
    assert mgr.registry.get("calc__add") is None and mgr.servers == {}
