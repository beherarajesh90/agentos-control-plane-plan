"""S1: approval gates in the runner (parking, grant, reject, edit, at-most-once, policy)."""

import pytest

from agentos.events.schema import EventType
from agentos.governance.approvals import ApprovalRule, Policy, classify
from agentos.llm.base import LLMResponse, ToolCall, Usage
from agentos.llm.providers import ScriptedProvider
from agentos.runtime.runner import AgentConfig, AgentRunner, rebuild
from agentos.runtime.tools import Tool, ToolMeta, ToolRegistry

E = EventType


def llm(calls=(), text=""):
    return LLMResponse(
        model="m", text=text, tool_calls=list(calls), usage=Usage(input_tokens=1, output_tokens=1)
    )


def call(id, name, **args):
    return ToolCall(id=id, name=name, arguments=args)


class World:
    """A registry with a counted gated tool ('send', no hints) and a read-only tool ('peek')."""

    def __init__(self):
        self.sent = []
        self.peeked = []
        self.reg = ToolRegistry()
        self.reg.register(
            Tool("send", "send", lambda a: self.sent.append(a) or f"sent {a}", meta=ToolMeta())
        )
        self.reg.register(
            Tool("peek", "peek", lambda a: self.peeked.append(a) or "peeked", meta=ToolMeta(read_only=True))
        )


def cfg(policy=None, **kw):
    base = dict(name="a", instructions="", model="m", tools=["send", "peek"], policy=policy or Policy())
    return AgentConfig(**{**base, **kw})


async def approvals(store, run_id):
    return [e for e in await store.read(run_id) if e.type is E.APPROVAL_REQUESTED]


async def decide(store, run_id, approval_id, grant=True, arguments=None, reason=None):
    payload = {"approval_id": approval_id, "decided_by": "admin"}
    if grant:
        payload["arguments"] = arguments
        if arguments is None:
            payload.pop("arguments")
        await store.append(run_id, E.APPROVAL_GRANTED, payload)
    else:
        await store.append(run_id, E.APPROVAL_REJECTED, {**payload, "reason": reason or "no"})


async def types(store, run_id):
    return [e.type for e in await store.read(run_id)]


# ---- classification -------------------------------------------------------------------------


def test_classification_precedence_and_defaults():
    ro, unknown = ToolMeta(read_only=True), ToolMeta()
    p = Policy()
    assert classify("t", ro, p).action == "allow" and classify("t", ro, p).source == "hint"
    assert classify("t", unknown, p).action == "require"  # fail closed
    assert classify("t", None, p).action == "require"
    assert classify("t", ro, Policy(trust_read_only_hints=False)).action == "require"
    rules = [ApprovalRule(match="fs__*", action="allow"), ApprovalRule(match="fs__write_*", action="require")]
    assert classify("fs__write_file", unknown, Policy(rules=rules)).action == "require"  # stricter wins
    assert classify("fs__read_file", unknown, Policy(rules=rules)).action == "allow"
    deny = Policy(rules=[*rules, ApprovalRule(match="fs__write_file", action="deny")])
    assert classify("fs__write_file", unknown, deny).action == "deny"
    # an explicit require beats a read-only hint
    assert classify("x", ro, Policy(rules=[ApprovalRule(match="x", action="require")])).action == "require"


# ---- gate behaviour -------------------------------------------------------------------------


async def test_gated_call_parks_without_executing(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")])])
    state = await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    assert state.parked and not state.finished
    assert w.sent == []
    t = await types(store, "r")
    assert E.APPROVAL_REQUESTED in t and E.TOOL_CALLED not in t and E.RUN_COMPLETED not in t
    req = (await approvals(store, "r"))[0].payload
    assert req["policy"]["source"] == "default" and req["expires_at"] and req["call"]["name"] == "send"


async def test_restart_while_parked_writes_nothing(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")])])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    n = len(await store.read("r"))
    for _ in range(3):
        again = await AgentRunner(store, ScriptedProvider([]), w.reg).run("r")
        assert again.parked
    assert len(await store.read("r")) == n


async def test_grant_runs_tool_exactly_once_and_run_completes(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    appr = (await approvals(store, "r"))[0]
    await decide(store, "r", appr.event_id)
    final = await AgentRunner(store, provider, w.reg).run("r")
    assert final.finished and not final.failed and w.sent == [{"to": "a"}]
    called = [e for e in await store.read("r") if e.type is E.TOOL_CALLED]
    assert len(called) == 1 and called[0].payload["approval_id"] == appr.event_id
    # a later pass is a no-op
    await AgentRunner(store, provider, w.reg).run("r")
    assert w.sent == [{"to": "a"}]


async def test_reject_returns_error_to_model_and_run_continues(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="ok, skipped")])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    await decide(store, "r", (await approvals(store, "r"))[0].event_id, grant=False, reason="not now")
    final = await AgentRunner(store, provider, w.reg).run("r")
    assert final.finished and not final.failed and w.sent == []
    seen = provider.requests[-1].messages[-1].tool_results[0]
    assert seen.is_error and "rejected" in seen.content and "not now" in seen.content


async def test_edit_runs_with_edited_arguments_and_tells_the_model(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    await decide(store, "r", (await approvals(store, "r"))[0].event_id, arguments={"to": "safe"})
    await AgentRunner(store, provider, w.reg).run("r")
    assert w.sent == [{"to": "safe"}]
    seen = provider.requests[-1].messages[-1].tool_results[0].content
    assert "reviewer note: arguments edited by reviewer" in seen and '"to": "safe"' in seen
    # the note sits outside the untrusted wrapper
    assert seen.index("</untrusted_tool_output>") < seen.index("[reviewer note")


async def test_mixed_turn_keeps_model_order_and_parks_at_the_gate(store):
    w = World()
    turn = [call("c1", "peek", n=1), call("c2", "send", to="a"), call("c3", "peek", n=2)]
    provider = ScriptedProvider([llm(turn), llm(text="done")])
    state = await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    assert state.parked and w.peeked == [{"n": 1}] and w.sent == []  # c3 waits behind c2
    await decide(store, "r", (await approvals(store, "r"))[0].event_id)
    final = await AgentRunner(store, provider, w.reg).run("r")
    assert final.finished and w.peeked == [{"n": 1}, {"n": 2}] and w.sent == [{"to": "a"}]
    results = provider.requests[-1].messages[-1].tool_results
    assert [r.tool_call_id for r in results] == ["c1", "c2", "c3"]


async def test_gated_tool_never_runs_twice_after_a_crash(store):
    class Crash(BaseException):
        pass

    ran = []

    def exploding(a):
        ran.append(a)
        raise Crash()

    broken = ToolRegistry()
    broken.register(Tool("send", "send", exploding, meta=ToolMeta()))
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    c = cfg(tools=["send"])
    await AgentRunner(store, provider, broken).run("r", "go", c)
    await decide(store, "r", (await approvals(store, "r"))[0].event_id)
    with pytest.raises(Crash):
        await AgentRunner(store, provider, broken).run("r")
    assert len(ran) == 1

    healthy = World()
    final = await AgentRunner(store, provider, healthy.reg).run("r")
    assert final.finished and healthy.sent == [] and len(ran) == 1  # not re-executed
    seen = provider.requests[-1].messages[-1].tool_results[0]
    assert seen.is_error and "outcome unknown" in seen.content


async def test_re_requesting_a_rejected_call_trips_loop_detection(store):
    w = World()
    same = [llm([call(f"c{i}", "send", to="a")]) for i in range(1, 5)]
    provider = ScriptedProvider(same)
    c = cfg(loop_threshold=3)
    state = await AgentRunner(store, provider, w.reg).run("r", "go", c)
    for _ in range(4):
        if state.finished:
            break
        appr = (await approvals(store, "r"))[-1]
        await decide(store, "r", appr.event_id, grant=False)
        state = await AgentRunner(store, provider, w.reg).run("r")
    assert state.failed and E.LOOP_DETECTED in await types(store, "r")
    assert len(await approvals(store, "r")) == 2  # the third attempt was refused, not queued


async def test_read_only_hint_runs_without_approval(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "peek", n=1)]), llm(text="done")])
    final = await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    assert final.finished and w.peeked == [{"n": 1}] and E.APPROVAL_REQUESTED not in await types(store, "r")


async def test_explicit_rules_override_hints_and_defaults(store):
    w = World()
    # require beats the read-only hint
    p1 = Policy(rules=[ApprovalRule(match="peek", action="require")])
    provider = ScriptedProvider([llm([call("c1", "peek", n=1)])])
    s1 = await AgentRunner(store, provider, w.reg).run("r1", "go", cfg(p1))
    assert s1.parked and w.peeked == []
    # allow lets an un-annotated tool run
    p2 = Policy(rules=[ApprovalRule(match="send", action="allow")])
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    s2 = await AgentRunner(store, provider, w.reg).run("r2", "go", cfg(p2))
    assert s2.finished and w.sent == [{"to": "a"}]
    # deny returns an error result and never asks a human
    p3 = Policy(rules=[ApprovalRule(match="send", action="deny")])
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    s3 = await AgentRunner(store, provider, w.reg).run("r3", "go", cfg(p3))
    assert s3.finished and len(w.sent) == 1
    assert "denied by policy" in provider.requests[-1].messages[-1].tool_results[0].content
    assert E.APPROVAL_REQUESTED not in await types(store, "r3")


async def test_legacy_config_without_policy_is_not_gated(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    c = AgentConfig(name="a", instructions="", model="m", tools=["send"])  # policy=None
    final = await AgentRunner(store, provider, w.reg).run("r", "go", c)
    assert final.finished and w.sent == [{"to": "a"}]


async def test_tool_off_the_allowlist_never_reaches_approval(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    final = await AgentRunner(store, provider, w.reg).run("r", "go", cfg(tools=["peek"]))
    assert final.finished and w.sent == [] and E.APPROVAL_REQUESTED not in await types(store, "r")
    assert "not permitted" in provider.requests[-1].messages[-1].tool_results[0].content


async def test_first_decision_wins_and_late_decisions_are_ignored(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    appr = (await approvals(store, "r"))[0].event_id
    await decide(store, "r", appr, grant=False, reason="first")
    await decide(store, "r", appr, grant=True)  # arrives later; must not flip the outcome
    await AgentRunner(store, provider, w.reg).run("r")
    assert w.sent == []


async def test_rebuild_equals_live_state_through_a_gated_run(store):
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    await decide(store, "r", (await approvals(store, "r"))[0].event_id, arguments={"to": "b"})
    live = await AgentRunner(store, provider, w.reg).run("r")
    rebuilt = rebuild(await store.read("r"))
    assert rebuilt.messages == live.messages
    assert rebuilt.total_tokens == live.total_tokens and rebuilt.finished


async def test_pending_approval_cap_and_plain_system_text(store):
    w = World()
    many = [call(f"c{i}", "send", n=i) for i in range(12)]
    provider = ScriptedProvider([llm(many)])
    state = await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    assert state.parked
    assert len(await approvals(store, "r")) == 10  # cap per turn
    over = [e for e in await store.read("r") if e.type is E.TOOL_RESULT]
    assert len(over) == 2 and all("too many tool calls" in e.payload["content"] for e in over)


async def test_denied_calls_count_toward_loop_detection(store):
    w = World()
    deny = Policy(rules=[ApprovalRule(match="send", action="deny")])
    provider = ScriptedProvider([llm([call(f"c{i}", "send", to="a")]) for i in range(1, 6)])
    state = await AgentRunner(store, provider, w.reg).run("r", "go", cfg(deny, loop_threshold=3))
    assert state.failed and E.LOOP_DETECTED in await types(store, "r")
    assert w.sent == []
    # denial text is platform text, not wrapped as untrusted tool output
    first = provider.requests[1].messages[-1].tool_results[0].content
    assert "denied by policy" in first and "<untrusted_tool_output" not in first


async def test_rebuild_equals_live_after_denials_and_rejections(store):
    w = World()
    deny = Policy(rules=[ApprovalRule(match="peek", action="deny")])
    provider = ScriptedProvider([llm([call("c1", "peek", n=1)]), llm(text="done")])
    live = await AgentRunner(store, provider, w.reg).run("r", "go", cfg(deny))
    assert rebuild(await store.read("r")).messages == live.messages


async def test_over_cap_first_call_is_answered_once_and_never_executed(store, monkeypatch):
    import agentos.runtime.runner as runner_module

    monkeypatch.setattr(runner_module, "MAX_PENDING", 0)  # even the first gated call overflows
    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")]), llm(text="done")])
    final = await AgentRunner(store, provider, w.reg).run("r", "go", cfg())
    assert final.finished and w.sent == []
    evs = await store.read("r")
    assert [e.type for e in evs].count(E.TOOL_RESULT) == 1 and E.TOOL_CALLED not in [e.type for e in evs]


async def test_pending_list_excludes_runs_that_have_ended(store):
    from agentos.governance.approvals import pending_approvals

    w = World()
    provider = ScriptedProvider([llm([call("c1", "send", to="a")])])
    await AgentRunner(store, provider, w.reg).run("r", "go", cfg(), )
    assert len(await pending_approvals(store, "default")) == 1
    await store.append("r", E.RUN_CANCELLED, {"by": "admin"})
    assert await pending_approvals(store, "default") == []
