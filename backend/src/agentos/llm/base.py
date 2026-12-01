"""Provider-neutral LLM types and interface."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResultBlock(BaseModel):
    tool_call_id: str
    content: str
    is_error: bool = False


class Message(BaseModel):
    """role=user may carry tool results; role=assistant may carry tool calls."""

    role: Literal["user", "assistant"]
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResultBlock] = Field(default_factory=list)
    # Opaque provider content blocks (e.g. Anthropic thinking blocks with signatures) that must
    # be replayed unchanged on later requests. Other providers ignore this.
    provider_blocks: list[dict[str, Any]] | None = None


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMRequest(BaseModel):
    model: str
    system: str = ""
    messages: list[Message]
    tools: list[ToolSpec] = Field(default_factory=list)
    max_tokens: int = 4096
    # Used by providers that accept it. Claude models reject sampling parameters, so the
    # Anthropic provider never sends it.
    temperature: float = 0.0
    effort: str | None = None  # Anthropic output_config.effort: low|medium|high|xhigh|max


class LLMResponse(BaseModel):
    model: str
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    stop_reason: str = "end_turn"
    stop_category: str | None = None  # refusal category when stop_reason == "refusal"
    provider_blocks: list[dict[str, Any]] | None = None


class LLMProvider(Protocol):
    name: str

    async def complete(self, request: LLMRequest) -> LLMResponse: ...


class Pricing(BaseModel):
    """USD per million tokens. Configure per model; unknown models cost 0 and are flagged."""

    input_per_mtok: float
    output_per_mtok: float


def cost_usd(usage: Usage, pricing: Pricing | None) -> float:
    if pricing is None:
        return 0.0
    return (
        usage.input_tokens * pricing.input_per_mtok + usage.output_tokens * pricing.output_per_mtok
    ) / 1_000_000
