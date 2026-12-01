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
from dataclasses import dataclass, field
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
from agentos.governance.injection import scan, wrap
from agentos.runtime.tools import ToolRegistry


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
    finished: bool = False
    failed: bool = False
    final_text: str = ""


def signature(call: ToolCall) -> str:
    return f"{call.name}:{json.dumps(call.arguments, sort_keys=True)}"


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
            turn_calls[:] = resp.tool_calls
            state.last_llm_event_id = e.event_id
            state.final_text = resp.text
        elif e.type is EventType.TOOL_CALLED:
            call = ToolCall.model_validate(e.payload["call"])
            state.called_ids.add(call.id)
            state.call_signatures.append(signature(call))
        elif e.type is EventType.TOOL_RESULT:
            state.results[e.payload["tool_call_id"]] = ToolResultBlock(
                tool_call_id=e.payload["tool_call_id"],
                content=wrap(
                    e.payload.get("name", "tool"), e.payload["content"], e.payload.get("flags", [])
                ),
                is_error=e.payload.get("is_error", False),
            )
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
    ) -> None:
        self.store = store
        self.provider = provider
        self.tools = tools
        self.pricing = pricing or {}
        self.tenant_id = tenant_id
        # strict: a model without a price entry cannot run, so cost budgets can never be a no-op.
        self.strict_pricing = strict_pricing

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

    async def _execute_pending(self, run_id: str, state: RunState) -> RunState | None:
        cfg = state.config
        assert cfg is not None
        for call in state.pending_calls:
            sig = signature(call)
            # A resumed call already announced (ToolCalled replayed in the log) is in the history
            # once; only a brand-new call adds one occurrence.
            occurrences = state.call_signatures.count(sig) + (0 if call.id in state.called_ids else 1)
            if occurrences >= cfg.loop_threshold:
                return await self._fail(
                    run_id, state, f"loop detected: {sig}", EventType.LOOP_DETECTED
                )
            called = None
            if call.id not in state.called_ids:
                called = await self._emit(
                    run_id,
                    state,
                    EventType.TOOL_CALLED,
                    {"call": call.model_dump()},
                    parent_id=state.last_llm_event_id,
                )
                state.called_ids.add(call.id)
                state.call_signatures.append(sig)
            content, is_error = await self._invoke(cfg, call)
            flags = scan(content)  # untrusted tool output: flag, then wrap before the model sees it
            await self._emit(
                run_id,
                state,
                EventType.TOOL_RESULT,
                {
                    "tool_call_id": call.id,
                    "name": call.name,
                    "content": content,
                    "is_error": is_error,
                    "flags": flags,
                },
                parent_id=called.event_id if called else state.last_llm_event_id,
            )
            state.results[call.id] = ToolResultBlock(
                tool_call_id=call.id, content=wrap(call.name, content, flags), is_error=is_error
            )
        if state.pending_calls:
            turn = state.messages[-1].tool_calls
            state.messages.append(
                Message(role="user", tool_results=[state.results[c.id] for c in turn])
            )
            state.results = {}
            state.pending_calls = []
        return None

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
        failed = await self._execute_pending(run_id, state)
        if failed:
            return failed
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
            failed = await self._execute_pending(run_id, state)
            if failed:
                return failed
