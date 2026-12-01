"""Agent loop. State is rebuilt from the event log alone, so a run survives restarts.

Event payload contract:
  RunStarted : {goal, agent: AgentConfig}
  StepStarted: {step}
  LLMCalled  : {request: summary, response: LLMResponse, cost_usd}
               (request messages are derivable from prior events, so only a summary is stored)
  ToolCalled : {call: ToolCall}
  ToolResult : {tool_call_id, content, is_error}
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel

from agentos.events.schema import TERMINAL_EVENTS, Event, EventType
from agentos.events.store import EventStore
from agentos.llm.base import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    Message,
    Pricing,
    ToolCall,
    ToolResultBlock,
    cost_usd,
)
from agentos.governance.approvals import Decision, Policy, classify
from agentos.governance.injection import scan, wrap
from agentos.runtime.tools import ToolRegistry


MAX_PENDING = 10  # approvals awaiting a human per assistant turn


class AgentConfig(BaseModel):
    name: str
    instructions: str
    model: str
    tools: list[str] = []  # allowlist; anything else is refused
    max_steps: int = 20
    max_total_tokens: int = 200_000
    max_cost_usd: float = 1.0
    loop_threshold: int = 3  # identical tool call repeated this many times => loop
    max_tokens: int = 4096  # includes thinking tokens on Claude models
    effort: str | None = None  # Claude output_config.effort; None = model default
    # None = no gating (legacy logs and the public demo). Admin runs always carry a policy.
    policy: Policy | None = None


@dataclass
class ApprovalState:
    id: str  # event_id of the ApprovalRequested event
    call: ToolCall
    status: str = "pending"  # pending | granted | rejected
    arguments: dict[str, Any] | None = None  # as approved (possibly edited)
    reason: str | None = None
    expires_at: str | None = None


@dataclass
class RunState:
    config: AgentConfig | None = None
    goal: str = ""
    messages: list[Message] = field(default_factory=list)
    step: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    call_signatures: list[str] = field(default_factory=list)
    called_ids: set[str] = field(default_factory=set)
    results: dict[str, ToolResultBlock] = field(default_factory=dict)  # current assistant turn
    pending_calls: list[ToolCall] = field(default_factory=list)  # calls lacking a result
    last_llm_event_id: str | None = None
    tools_hash: str | None = None
    # Per assistant turn (reset when the next LLMCalled is folded):
    approvals: dict[str, ApprovalState] = field(default_factory=dict)  # by tool_call_id
    approval_by_id: dict[str, str] = field(default_factory=dict)  # approval_id -> tool_call_id
    started_gated: set[str] = field(default_factory=set)  # gated calls whose execution began
    flags_seen: list[str] = field(default_factory=list)  # injection flags so far (risk signal)
    parked: bool = False
    finished: bool = False
    failed: bool = False
    final_text: str = ""


def signature(call: ToolCall) -> str:
    return f"{call.name}:{json.dumps(call.arguments, sort_keys=True)}"


def render_result(name: str, payload: dict[str, Any]) -> str:
    """What the model sees: wrapped untrusted output, plus any reviewer note outside the wrapper.

    Platform and reviewer text (rejections, denials, unknown outcomes) is not tool output, so it
    is rendered plainly and the model does not discount it as untrusted data.
    """
    if payload.get("plain"):
        return payload["content"]
    text = wrap(name, payload["content"], payload.get("flags", []))
    note = payload.get("reviewer_note")
    return f"{text}\n[reviewer note: {note}]" if note else text


def rebuild(events: list[Event]) -> RunState:
    """Fold the event log into runnable state. The only way state is ever constructed."""
    state = RunState()
    turn_calls: list[ToolCall] = []

    def flush_results() -> None:
        # Close the previous assistant turn once every tool call has a result.
        if turn_calls and all(c.id in state.results for c in turn_calls):
            state.messages.append(
                Message(role="user", tool_results=[state.results[c.id] for c in turn_calls])
            )
            turn_calls.clear()
            state.results = {}

    for e in events:
        if e.type is EventType.RUN_STARTED:
            state.config = AgentConfig.model_validate(e.payload["agent"])
            state.goal = e.payload["goal"]
            state.messages.append(Message(role="user", text=state.goal))
        elif e.type is EventType.STEP_STARTED:
            state.step = e.payload["step"]
        elif e.type is EventType.LLM_CALLED:
            flush_results()
            resp = LLMResponse.model_validate(e.payload["response"])
            state.total_tokens += resp.usage.total
            state.total_cost_usd += e.payload.get("cost_usd", 0.0)
            state.messages.append(
                Message(
                    role="assistant",
                    text=resp.text,
                    tool_calls=resp.tool_calls,
                    provider_blocks=resp.provider_blocks,
                )
            )
            state.tools_hash = e.payload.get("request", {}).get("tools_hash", state.tools_hash)
            state.called_ids = set()  # tool-call ids are only unique within one assistant turn
            state.approvals, state.approval_by_id, state.started_gated = {}, {}, set()
            turn_calls[:] = resp.tool_calls
            state.last_llm_event_id = e.event_id
            state.final_text = resp.text
        elif e.type is EventType.TOOL_CALLED:
            call = ToolCall.model_validate(e.payload["call"])
            state.called_ids.add(call.id)
            state.call_signatures.append(signature(call))
            if e.payload.get("approval_id"):
                state.started_gated.add(call.id)
        elif e.type is EventType.APPROVAL_REQUESTED:
            p = e.payload
            state.approvals[p["tool_call_id"]] = ApprovalState(
                id=e.event_id, call=ToolCall.model_validate(p["call"]), expires_at=p.get("expires_at")
            )
            state.approval_by_id[e.event_id] = p["tool_call_id"]
        elif e.type in (EventType.APPROVAL_GRANTED, EventType.APPROVAL_REJECTED):
            call_id = state.approval_by_id.get(e.payload.get("approval_id", ""))
            appr = state.approvals.get(call_id) if call_id else None
            if appr and appr.status == "pending":  # first decision wins
                if e.type is EventType.APPROVAL_GRANTED:
                    appr.status = "granted"
                    appr.arguments = e.payload.get("arguments", appr.call.arguments)
                else:
                    appr.status = "rejected"
                    appr.reason = e.payload.get("reason")
                    # A model that keeps re-requesting a rejected call must trip loop detection.
                    state.call_signatures.append(signature(appr.call))
        elif e.type is EventType.TOOL_RESULT:
            state.results[e.payload["tool_call_id"]] = ToolResultBlock(
                tool_call_id=e.payload["tool_call_id"],
                content=render_result(e.payload.get("name", "tool"), e.payload),
                is_error=e.payload.get("is_error", False),
            )
            state.flags_seen.extend(e.payload.get("flags", []))
            if e.payload.get("count_signature"):
                state.call_signatures.append(e.payload["count_signature"])
        if e.type in TERMINAL_EVENTS:
            state.finished = True
            state.failed = e.type is EventType.RUN_FAILED
    flush_results()
    state.pending_calls = [c for c in turn_calls if c.id not in state.results]
    return state


class AgentRunner:
    def __init__(
        self,
        store: EventStore,
        provider: LLMProvider,
        tools: ToolRegistry,
        pricing: dict[str, Pricing] | None = None,
        *,
        tenant_id: str = "default",
        strict_pricing: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.provider = provider
        self.tools = tools
        self.pricing = pricing or {}
        self.tenant_id = tenant_id
        # strict: a model without a price entry cannot run, so cost budgets can never be a no-op.
        self.strict_pricing = strict_pricing
        self.clock = clock

    async def run(
        self, run_id: str, goal: str | None = None, config: AgentConfig | None = None
    ) -> RunState:
        """Start a run, or resume it if events already exist."""
        events = await self.store.read(run_id)
        if not events:
            if goal is None or config is None:
                raise ValueError("new run needs goal and config")
            await self.store.append(
                run_id,
                EventType.RUN_STARTED,
                {"goal": goal, "agent": config.model_dump()},
                tenant_id=self.tenant_id,
                agent_id=config.name,
            )
            events = await self.store.read(run_id)
        state = rebuild(events)
        if state.finished or state.config is None:
            return state
        return await self._loop(run_id, state)

    async def _emit(
        self, run_id: str, state: RunState, type: EventType, payload: dict[str, Any], **kw: Any
    ) -> Event:
        assert state.config is not None
        return await self.store.append(
            run_id, type, payload, tenant_id=self.tenant_id, agent_id=state.config.name, **kw
        )

    @staticmethod
    def _totals(state: RunState) -> dict[str, Any]:
        """Totals ride on terminal events so a parent can roll up cost without folding the child."""
        return {"total_cost_usd": state.total_cost_usd, "total_tokens": state.total_tokens}

    async def _fail(self, run_id: str, state: RunState, reason: str, kind: EventType | None = None):
        if kind:
            await self._emit(run_id, state, kind, {"reason": reason})
        await self._emit(
            run_id, state, EventType.RUN_FAILED, {"reason": reason, **self._totals(state)}
        )
        state.finished = state.failed = True
        return state

    async def _request_approval(
        self, run_id: str, state: RunState, call: ToolCall, decision: Decision, policy: Policy
    ) -> None:
        ttl = decision.ttl_s or policy.approval_ttl_s
        event = await self._emit(
            run_id,
            state,
            EventType.APPROVAL_REQUESTED,
            {
                "tool_call_id": call.id,
                "turn_id": state.last_llm_event_id,
                "call": call.model_dump(),
                "policy": {"action": decision.action, "rule": decision.rule, "source": decision.source},
                "expires_at": (self.clock() + timedelta(seconds=ttl)).isoformat(),
                "context": {"recent_flags": sorted(set(state.flags_seen))},
            },
            parent_id=state.last_llm_event_id,
        )
        state.approvals[call.id] = ApprovalState(id=event.event_id, call=call)
        state.approval_by_id[event.event_id] = call.id

    async def _emit_result(
        self,
        run_id: str,
        state: RunState,
        call: ToolCall,
        content: str,
        is_error: bool,
        parent_id: str | None,
        **extra: Any,
    ) -> None:
        flags = [] if extra.get("plain") else scan(content)  # untrusted output: flag + wrap
        payload = {
            "tool_call_id": call.id,
            "name": call.name,
            "content": content,
            "is_error": is_error,
            "flags": flags,
            **extra,
        }
        await self._emit(run_id, state, EventType.TOOL_RESULT, payload, parent_id=parent_id)
        state.results[call.id] = ToolResultBlock(
            tool_call_id=call.id, content=render_result(call.name, payload), is_error=is_error
        )
        state.flags_seen.extend(flags)

    async def _execute_pending(self, run_id: str, state: RunState) -> str:
        """Run the current turn's tool calls. Returns 'done', 'failed' or 'parked'.

        Parked means a call waits for a human decision: nothing is held in memory, the caller
        returns, and any later `run()` rebuilds from the log and continues from here.
        """
        cfg = state.config
        assert cfg is not None
        policy = cfg.policy
        allowed = set(self.tools.resolve(cfg.tools))
        calls = [c for c in state.pending_calls if c.id not in state.results]

        # Pass 1: announce an approval request for every gated call (idempotent: a restart
        # while parked finds the requests already in the log and writes nothing).
        if policy is not None:
            for call in calls:
                if call.id in state.approvals or call.id in state.called_ids or call.name not in allowed:
                    continue
                tool = self.tools.get(call.name)
                decision = classify(call.name, tool.meta if tool else None, policy)
                if decision.action != "require":
                    continue
                sig = signature(call)
                if state.call_signatures.count(sig) + 1 >= cfg.loop_threshold:
                    await self._fail(run_id, state, f"loop detected: {sig}", EventType.LOOP_DETECTED)
                    return "failed"
                if sum(1 for a in state.approvals.values() if a.status == "pending") >= MAX_PENDING:
                    await self._emit_result(
                        run_id, state, call,
                        "too many tool calls are awaiting approval; wait for decisions first",
                        True, state.last_llm_event_id, plain=True,
                    )
                    continue
                await self._request_approval(run_id, state, call, decision, policy)

        # Pass 2: execute in model order; a pending approval stops the pass.
        for call in calls:
            if call.id in state.results:
                continue  # already answered in pass 1 (e.g. over the pending cap)
            appr = state.approvals.get(call.id)
            if call.id in state.started_gated:
                # Execution began but no result was recorded: the process died mid-call. Never
                # run a gated tool twice; report the unknown outcome to the model.
                await self._emit_result(
                    run_id, state, call,
                    "outcome unknown: the process restarted during execution; verify before retrying",
                    True, appr.id if appr else state.last_llm_event_id,
                    approval_id=appr.id if appr else None, plain=True,
                )
                continue
            if appr is not None:
                if appr.status == "pending":
                    state.parked = True
                    return "parked"
                if appr.status == "rejected":
                    await self._emit_result(
                        run_id, state, call,
                        f"The reviewer rejected this tool call ({appr.reason or 'no reason given'}). "
                        "Do not repeat the same call.",
                        True, appr.id, approval_id=appr.id, rejected=True, plain=True,
                    )
                    continue
                # granted: run with the approved (possibly edited) arguments
                args = appr.arguments if appr.arguments is not None else call.arguments
                run_call = call.model_copy(update={"arguments": args})
                note = None
                if args != call.arguments:
                    note = f"arguments edited by reviewer: {json.dumps(args, sort_keys=True)}"
                called = await self._emit(
                    run_id, state, EventType.TOOL_CALLED,
                    {"call": run_call.model_dump(), "approval_id": appr.id},
                    parent_id=appr.id,
                )
                state.called_ids.add(call.id)
                state.started_gated.add(call.id)
                state.call_signatures.append(signature(run_call))
                content, is_error = await self._invoke(cfg, run_call)
                await self._emit_result(
                    run_id, state, call, content, is_error, called.event_id,
                    approval_id=appr.id, **({"reviewer_note": note} if note else {}),
                )
                continue

            if policy is not None and call.id not in state.called_ids and call.name in allowed:
                tool = self.tools.get(call.name)
                decision = classify(call.name, tool.meta if tool else None, policy)
                if decision.action == "deny":
                    sig = signature(call)
                    if state.call_signatures.count(sig) + 1 >= cfg.loop_threshold:
                        await self._fail(run_id, state, f"loop detected: {sig}", EventType.LOOP_DETECTED)
                        return "failed"
                    await self._emit_result(
                        run_id, state, call,
                        f"This tool call is denied by policy (rule {decision.rule}).",
                        True, state.last_llm_event_id, plain=True, count_signature=sig,
                    )
                    state.call_signatures.append(sig)
                    continue

            sig = signature(call)
            # A resumed call already announced (ToolCalled replayed in the log) is in the history
            # once; only a brand-new call adds one occurrence.
            occurrences = state.call_signatures.count(sig) + (0 if call.id in state.called_ids else 1)
            if occurrences >= cfg.loop_threshold:
                await self._fail(run_id, state, f"loop detected: {sig}", EventType.LOOP_DETECTED)
                return "failed"
            called = None
            if call.id not in state.called_ids:
                called = await self._emit(
                    run_id, state, EventType.TOOL_CALLED, {"call": call.model_dump()},
                    parent_id=state.last_llm_event_id,
                )
                state.called_ids.add(call.id)
                state.call_signatures.append(sig)
            content, is_error = await self._invoke(cfg, call)
            await self._emit_result(
                run_id, state, call, content, is_error,
                called.event_id if called else state.last_llm_event_id,
            )

        if state.pending_calls:
            turn = state.messages[-1].tool_calls
            state.messages.append(
                Message(role="user", tool_results=[state.results[c.id] for c in turn])
            )
            state.results = {}
            state.pending_calls = []
        state.parked = False
        return "done"

    async def _invoke(self, cfg: AgentConfig, call: ToolCall) -> tuple[str, bool]:
        if call.name not in self.tools.resolve(cfg.tools):
            return f"tool not permitted for agent '{cfg.name}': {call.name}", True
        tool = self.tools.get(call.name)
        if tool is None:
            return f"unknown tool: {call.name}", True
        try:
            return await tool.call(call.arguments), False
        except Exception as exc:  # tool failures are data for the model, not run failures
            return f"{type(exc).__name__}: {exc}", True

    async def _loop(self, run_id: str, state: RunState) -> RunState:
        cfg = state.config
        assert cfg is not None
        if self.strict_pricing and cfg.model not in self.pricing:
            return await self._fail(run_id, state, f"no pricing configured for model {cfg.model}")
        outcome = await self._execute_pending(run_id, state)
        if outcome != "done":
            return state  # failed (state is terminal) or parked (waiting for a human)
        while True:
            if state.step >= cfg.max_steps:
                return await self._fail(
                    run_id, state, f"max_steps {cfg.max_steps}", EventType.BUDGET_EXCEEDED
                )
            if state.total_tokens >= cfg.max_total_tokens:
                return await self._fail(
                    run_id, state, f"max_total_tokens {cfg.max_total_tokens}", EventType.BUDGET_EXCEEDED
                )
            if state.total_cost_usd >= cfg.max_cost_usd:
                return await self._fail(
                    run_id, state, f"max_cost_usd {cfg.max_cost_usd}", EventType.BUDGET_EXCEEDED
                )
            state.step += 1
            await self._emit(run_id, state, EventType.STEP_STARTED, {"step": state.step})
            request = LLMRequest(
                model=cfg.model,
                system=cfg.instructions,
                messages=state.messages,
                tools=self.tools.specs(cfg.tools),
                max_tokens=cfg.max_tokens,
                effort=cfg.effort,
            )
            # Record what the model saw without bloating every event: hashes always, the tool
            # schemas only when they change (MCP schemas drift over a run's lifetime).
            specs_json = json.dumps([t.model_dump() for t in request.tools], sort_keys=True)
            tools_hash = hashlib.sha256(specs_json.encode()).hexdigest()[:16]
            system_hash = hashlib.sha256(request.system.encode()).hexdigest()[:16]
            snapshot = (
                {"tool_specs": [t.model_dump() for t in request.tools]}
                if tools_hash != state.tools_hash
                else {}
            )
            try:
                response = await self.provider.complete(request)
            except Exception as exc:
                return await self._fail(run_id, state, f"llm error: {type(exc).__name__}: {exc}")
            # Key on the requested model: response.model may be a different variant string.
            cost = cost_usd(response.usage, self.pricing.get(cfg.model))
            llm_event = await self._emit(
                run_id,
                state,
                EventType.LLM_CALLED,
                {
                    "request": {
                        "model": request.model,
                        "n_messages": len(request.messages),
                        "tools": [t.name for t in request.tools],
                        "max_tokens": request.max_tokens,
                        "effort": request.effort,
                        "system_hash": system_hash,
                        "tools_hash": tools_hash,
                        **snapshot,
                    },
                    "response": response.model_dump(),
                    "cost_usd": cost,
                },
            )
            state.last_llm_event_id = llm_event.event_id
            state.called_ids = set()  # tool-call ids are only unique within one assistant turn
            state.approvals, state.approval_by_id, state.started_gated = {}, {}, set()
            state.tools_hash = tools_hash
            state.total_tokens += response.usage.total
            state.total_cost_usd += cost
            state.final_text = response.text
            state.messages.append(
                Message(
                    role="assistant",
                    text=response.text,
                    tool_calls=response.tool_calls,
                    provider_blocks=response.provider_blocks,
                )
            )
            if response.stop_reason == "refusal":
                category = f" ({response.stop_category})" if response.stop_category else ""
                return await self._fail(run_id, state, f"model refused{category}")
            if response.stop_reason == "max_tokens":
                # Truncated output (possibly a cut-off tool call) is a failure, not a success.
                return await self._fail(run_id, state, f"max_tokens {request.max_tokens} reached")
            if not response.tool_calls:
                await self._emit(
                    run_id,
                    state,
                    EventType.RUN_COMPLETED,
                    {"text": response.text, **self._totals(state)},
                )
                state.finished = True
                return state
            state.pending_calls = list(response.tool_calls)
            outcome = await self._execute_pending(run_id, state)
            if outcome != "done":
                return state
