"""Provider for OpenAI-compatible chat APIs (OpenRouter by default).

This is our own adapter behind the provider-neutral `LLMProvider` interface; it is how the
platform stays vendor-neutral. Messages and tools are translated to the chat-completions
format and responses back to `LLMResponse`.
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

from agentos.llm.base import LLMRequest, LLMResponse, Message, ToolCall, Usage

OPENROUTER_URL = "https://openrouter.ai/api/v1"
_STOP = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "content_filter": "refusal",
}


def to_openai_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
    for m in messages:
        if m.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if m.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for c in m.tool_calls
                ]
            out.append(msg)
            continue
        for r in m.tool_results:  # each result is its own `tool` message in this format
            out.append({"role": "tool", "tool_call_id": r.tool_call_id, "content": r.content})
        if m.text:
            out.append({"role": "user", "content": m.text})
    return out


def from_openai_response(resp: Any, requested_model: str) -> LLMResponse:
    choice = resp.choices[0]
    msg = choice.message
    calls: list[ToolCall] = []
    seen: set[str] = set()
    for tc in getattr(msg, "tool_calls", None) or []:
        try:
            args = json.loads(tc.function.arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be an object")
        except ValueError:
            # Surface malformed arguments to the tool (it will return an error the model can fix).
            args = {"_parse_error": str(tc.function.arguments)[:200]}
        # Some compatible servers omit ids or repeat them within one response. The synthesized id
        # is stored in the LLMCalled event, so rebuild sees exactly what the model was shown.
        call_id = tc.id if tc.id and tc.id not in seen else f"call_{uuid.uuid4().hex[:12]}"
        seen.add(call_id)
        calls.append(ToolCall(id=call_id, name=tc.function.name, arguments=args))
    usage = getattr(resp, "usage", None)
    return LLMResponse(
        model=getattr(resp, "model", None) or requested_model,
        text=msg.content or "",
        tool_calls=calls,
        usage=Usage(
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
        ),
        stop_reason="tool_use" if calls else _STOP.get(choice.finish_reason or "stop", "end_turn"),
    )


class OpenAICompatProvider:
    name = "openai-compat"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = OPENROUTER_URL,
        client: Any = None,
    ) -> None:
        if client is None:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(
                api_key=api_key or os.environ.get("OPENROUTER_API_KEY"),
                base_url=base_url,
                default_headers={"X-Title": "AgentOS"},  # attribution only; no user data
            )
        self._client = client

    async def complete(self, request: LLMRequest) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": to_openai_messages(request.system, request.messages),
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if request.tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                }
                for t in request.tools
            ]
        resp = await self._client.chat.completions.create(**kwargs)
        return from_openai_response(resp, request.model)
