from types import SimpleNamespace as NS

from agentos.llm.base import LLMRequest, LLMResponse, Message, ToolCall, ToolSpec, Usage
from agentos.llm.providers import (
    AnthropicProvider,
    ScriptedProvider,
    from_anthropic_response,
    to_anthropic_message,
)
from agentos.runtime.runner import AgentConfig, AgentRunner, rebuild
from agentos.runtime.tools import Tool, ToolRegistry


class Block:
    """Mimics an SDK content block: attribute access plus model_dump()."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self, mode="json", exclude_none=False):
        return {k: v for k, v in self.__dict__.items() if not (exclude_none and v is None)}


def sdk_response(content, stop="end_turn", details=None):
    return NS(
        model="claude-haiku-5-5",
        content=content,
        usage=NS(input_tokens=10, output_tokens=5),
        stop_reason=stop,
        stop_details=details,
    )


THINK = Block(type="thinking", thinking="plan", signature="sig-abc")
TOOL = Block(type="tool_use", id="tu1", name="add", input={"a": 1, "b": 2})
TEXT = Block(type="text", text="done", citations=None)


async def test_provider_never_sends_sampling_params_and_sends_effort():
    sent = {}

    async def create(**kw):
        sent.update(kw)
        return sdk_response([TEXT])

    p = AnthropicProvider(client=NS(messages=NS(create=create)))
    req = LLMRequest(
        model="claude-haiku-5-5",
        system="s",
        messages=[Message(role="user", text="hi")],
        tools=[ToolSpec(name="add", description="d")],
        temperature=0.0,
        effort="low",
    )
    await p.complete(req)
    assert "temperature" not in sent and "top_p" not in sent and "top_k" not in sent
    assert sent["output_config"] == {"effort": "low"}
    assert sent["tools"][0]["name"] == "add"


def test_response_keeps_thinking_blocks_and_drops_none_fields():
    r = from_anthropic_response(sdk_response([THINK, TOOL, TEXT], stop="tool_use"))
    assert r.tool_calls[0].name == "add" and r.text == "done"
    kinds = [b["type"] for b in r.provider_blocks]
    assert kinds == ["thinking", "tool_use", "text"]
    assert "citations" not in r.provider_blocks[2]  # None fields omitted
    assert r.provider_blocks[0]["signature"] == "sig-abc"


def test_assistant_message_replays_provider_blocks_unchanged():
    r = from_anthropic_response(sdk_response([THINK, TOOL], stop="tool_use"))
    msg = Message(role="assistant", tool_calls=r.tool_calls, provider_blocks=r.provider_blocks)
    assert to_anthropic_message(msg)["content"] == r.provider_blocks


def test_refusal_category_is_captured():
    r = from_anthropic_response(sdk_response([], stop="refusal", details=NS(category="cyber")))
    assert r.stop_reason == "refusal" and r.stop_category == "cyber"


def reg():
    r = ToolRegistry()
    r.register(Tool("add", "add", lambda a: a["a"] + a["b"]))
    return r


def llm(text="", calls=(), blocks=None, stop=None, category=None):
    return LLMResponse(
        model="claude-haiku-5-5",
        text=text,
        tool_calls=list(calls),
        usage=Usage(input_tokens=1, output_tokens=1),
        stop_reason=stop or ("tool_use" if calls else "end_turn"),
        stop_category=category,
        provider_blocks=blocks,
    )


async def test_thinking_block_survives_event_log_rebuild_and_next_request(store):
    blocks = [
        {"type": "thinking", "thinking": "plan", "signature": "sig-abc"},
        {"type": "tool_use", "id": "t1", "name": "add", "input": {"a": 1, "b": 2}},
    ]
    provider = ScriptedProvider(
        [llm(calls=[ToolCall(id="t1", name="add", arguments={"a": 1, "b": 2})], blocks=blocks), llm("3")]
    )
    cfg = AgentConfig(name="a", instructions="", model="claude-haiku-5-5", tools=["add"])
    await AgentRunner(store, provider, reg()).run("r1", "go", cfg)
    # live: the second request carries the first assistant turn's blocks verbatim
    assistant = [m for m in provider.requests[1].messages if m.role == "assistant"][0]
    assert assistant.provider_blocks == blocks
    # after a restart the log alone reproduces them
    rebuilt = [m for m in rebuild(await store.read("r1")).messages if m.role == "assistant"][0]
    assert rebuilt.provider_blocks == blocks


async def test_refusal_fails_run_with_category(store):
    provider = ScriptedProvider([llm(stop="refusal", category="cyber")])
    cfg = AgentConfig(name="a", instructions="", model="m", tools=[])
    state = await AgentRunner(store, provider, reg()).run("r1", "go", cfg)
    assert state.failed
    assert "refused (cyber)" in (await store.read("r1"))[-1].payload["reason"]


async def test_max_tokens_is_a_failure_not_a_success(store):
    provider = ScriptedProvider([llm("partial", stop="max_tokens")])
    cfg = AgentConfig(name="a", instructions="", model="m", tools=[])
    state = await AgentRunner(store, provider, reg()).run("r1", "go", cfg)
    assert state.failed
    assert "max_tokens" in (await store.read("r1"))[-1].payload["reason"]


async def test_tool_specs_snapshotted_once_unless_they_change(store):
    calls = [ToolCall(id="t1", name="add", arguments={"a": 1, "b": 1})]
    provider = ScriptedProvider([llm(calls=calls), llm("2")])
    cfg = AgentConfig(name="a", instructions="sys", model="m", tools=["add"])
    await AgentRunner(store, provider, reg()).run("r1", "go", cfg)
    reqs = [e.payload["request"] for e in await store.read("r1") if e.type.value == "LLMCalled"]
    assert "tool_specs" in reqs[0] and "tool_specs" not in reqs[1]
    assert reqs[0]["tools_hash"] == reqs[1]["tools_hash"] and reqs[0]["system_hash"]


async def test_resumed_tool_call_is_not_double_counted_by_loop_detection(store):
    class Crash(BaseException):
        pass

    def crash(_):
        raise Crash()

    # threshold 2: a single (resumed) call must not trip loop detection
    cfg = AgentConfig(name="a", instructions="", model="m", tools=["add"], loop_threshold=2)
    first = ScriptedProvider([llm(calls=[ToolCall(id="t1", name="add", arguments={"a": 1, "b": 1})])])
    broken = ToolRegistry()
    broken.register(Tool("add", "add", crash))
    try:
        await AgentRunner(store, first, broken).run("r1", "go", cfg)
    except Crash:
        pass
    resumed = await AgentRunner(store, ScriptedProvider([llm("2")]), reg()).run("r1")
    assert resumed.finished and not resumed.failed
