"""Concrete providers: scripted fake (tests, replay) and Anthropic."""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from agentos.llm.base import LLMRequest, LLMResponse, Message, ToolCall, Usage


class ScriptedProvider:
    """Returns pre-recorded responses in order. Used for tests and deterministic replay."""

    name = "scripted"

    def __init__(self, responses: Sequence[LLMResponse]) -> None:
        self._responses = list(responses)
        self.requests: list[LLMRequest] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if not self._responses:
            raise RuntimeError("ScriptedProvider exhausted")
        return self._responses.pop(0)


def to_anthropic_message(msg: Message) -> dict[str, Any]:
    if msg.role == "assistant" and msg.provider_blocks:
        # Replay exactly what the model returned (thinking blocks carry signatures that must be
        # passed back unchanged, especially across tool-use turns).
        return {"role": "assistant", "content": msg.provider_blocks}
    blocks: list[dict[str, Any]] = []
    for result in msg.tool_results:
        blocks.append(
            {
                "type": "tool_result",
                "tool_use_id": result.tool_call_id,
                "content": result.content,
                "is_error": result.is_error,
            }
        )
    if msg.text:
        blocks.append({"type": "text", "text": msg.text})
    for call in msg.tool_calls:
        blocks.append(
            {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
        )
    return {"role": msg.role, "content": blocks}


def from_anthropic_response(resp: Any) -> LLMResponse:
    text = "".join(b.text for b in resp.content if b.type == "text")
    calls = [
        ToolCall(id=b.id, name=b.name, arguments=dict(b.input))
        for b in resp.content
        if b.type == "tool_use"
    ]
    details = getattr(resp, "stop_details", None)
    return LLMResponse(
        model=resp.model,
        text=text,
        tool_calls=calls,
        usage=Usage(input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens),
        stop_reason=resp.stop_reason or "end_turn",
        stop_category=getattr(details, "category", None) if details else None,
        provider_blocks=[b.model_dump(mode="json", exclude_none=True) for b in resp.content],
    )


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str | None = None, client: Any = None) -> None:
        if client is None:
            from anthropic import AsyncAnthropic

            client = AsyncAnthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))
        self._client = client

    async def complete(self, request: LLMRequest) -> LLMResponse:
        # No temperature/top_p/top_k: current Claude models reject sampling parameters.
        # Thinking is left at the model default (adaptive/on); max_tokens includes thinking.
        kwargs: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": [to_anthropic_message(m) for m in request.messages],
        }
        if request.effort:
            kwargs["output_config"] = {"effort": request.effort}
        if request.system:
            kwargs["system"] = request.system
        if request.tools:
            kwargs["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in request.tools
            ]
        return from_anthropic_response(await self._client.messages.create(**kwargs))
