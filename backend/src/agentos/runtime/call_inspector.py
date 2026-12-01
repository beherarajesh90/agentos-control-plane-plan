"""Reconstruct exactly what was sent to a model for one recorded call.

Request messages are not stored in `LLMCalled` events (they are derivable from earlier events),
so the inspector folds the log up to just before the call, which yields the same messages the
runner sent, then renders them in the provider's own wire format using the same translation
functions the providers use. Nothing here is guessed.
"""

from __future__ import annotations

from typing import Any

from agentos.events.schema import Event, EventType
from agentos.llm.openai_compat import to_openai_messages
from agentos.llm.providers import to_anthropic_message
from agentos.runtime.runner import rebuild


def _tool_specs_at(events: list[Event], idx: int) -> list[dict[str, Any]]:
    """Tool schemas are snapshotted only when they change; carry the latest one forward."""
    for e in reversed(events[: idx + 1]):
        if e.type is EventType.LLM_CALLED and "tool_specs" in e.payload.get("request", {}):
            return e.payload["request"]["tool_specs"]
    return []


def wire_request(
    model: str, system: str, messages: list[Any], tools: list[dict[str, Any]], max_tokens: int,
    effort: str | None,
) -> dict[str, Any]:
    """The request body as the provider adapter sends it (Anthropic for claude-*, else OpenAI-style)."""
    if model.startswith("claude-"):
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [to_anthropic_message(m) for m in messages],
        }
        if effort:
            body["output_config"] = {"effort": effort}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [
                {"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
                for t in tools
            ]
        return {"format": "anthropic", "endpoint": "POST /v1/messages", "body": body}
    body = {
        "model": model,
        "messages": to_openai_messages(system, messages),
        "max_tokens": max_tokens,
        "temperature": 0.0,
    }
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["input_schema"],
                },
            }
            for t in tools
        ]
    return {"format": "openai-compatible", "endpoint": "POST /chat/completions", "body": body}


def reconstruct_call(events: list[Event], event_id: str) -> dict[str, Any]:
    idx = next(
        (i for i, e in enumerate(events) if e.event_id == event_id and e.type is EventType.LLM_CALLED),
        None,
    )
    if idx is None:
        raise KeyError(event_id)
    call = events[idx]
    state = rebuild(events[:idx])
    cfg = state.config
    assert cfg is not None
    summary = call.payload.get("request", {})
    tools = _tool_specs_at(events, idx)
    model = summary.get("model", cfg.model)
    max_tokens = summary.get("max_tokens", cfg.max_tokens)
    effort = summary.get("effort")

    step = next(
        (e for e in reversed(events[:idx]) if e.type is EventType.STEP_STARTED), None
    )
    latency_ms = int((call.ts - step.ts).total_seconds() * 1000) if step else None
    return {
        "event_id": event_id,
        "seq": call.seq,
        "agent": call.agent_id,
        "request": {
            "model": model,
            "system": cfg.instructions,
            "messages": [m.model_dump(exclude_none=True) for m in state.messages],
            "tools": tools,
            "max_tokens": max_tokens,
            "effort": effort,
            "system_hash": summary.get("system_hash"),
            "tools_hash": summary.get("tools_hash"),
        },
        "wire": wire_request(model, cfg.instructions, state.messages, tools, max_tokens, effort),
        "response": call.payload.get("response", {}),
        "cost_usd": call.payload.get("cost_usd", 0.0),
        "latency_ms": latency_ms,
    }
