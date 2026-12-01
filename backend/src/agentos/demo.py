"""Zero-cost demo provider and tools so the platform runs without an API key."""

from __future__ import annotations

from agentos.llm.base import LLMRequest, LLMResponse, ToolCall, Usage
from agentos.runtime.runner import AgentConfig
from agentos.runtime.tools import Tool, ToolRegistry

DEMO_AGENT = AgentConfig(
    name="demo-agent",
    instructions="You are a demo agent. Use the add tool, then answer briefly.",
    model="demo",
    tools=["add"],
    max_steps=5,
)


class DemoProvider:
    """Deterministic: step 1 calls add, step 2 answers with the tool result."""

    name = "demo"

    async def complete(self, request: LLMRequest) -> LLMResponse:
        usage = Usage(input_tokens=20, output_tokens=10)
        last = request.messages[-1]
        if last.tool_results:
            return LLMResponse(model="demo", text=f"The answer is {last.tool_results[0].content}.", usage=usage)
        return LLMResponse(
            model="demo",
            tool_calls=[ToolCall(id="demo-call-1", name="add", arguments={"a": 2, "b": 3})],
            usage=usage,
            stop_reason="tool_use",
        )


def demo_tools() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(
        Tool(
            "add",
            "Add two integers",
            lambda a: a["a"] + a["b"],
            {
                "type": "object",
                "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                "required": ["a", "b"],
            },
        )
    )
    return reg
