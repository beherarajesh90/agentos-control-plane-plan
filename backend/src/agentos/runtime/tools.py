"""Tool registry. MCP-discovered tools will register here too (phase 3)."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from agentos.llm.base import ToolSpec

ToolFn = Callable[[dict[str, Any]], str | Awaitable[str]]


@dataclass
class Tool:
    name: str
    description: str
    fn: ToolFn
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name, description=self.description, input_schema=self.input_schema
        )

    async def call(self, arguments: dict[str, Any]) -> str:
        result = self.fn(arguments)
        if inspect.isawaitable(result):
            result = await result
        return str(result)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def specs(self, names: list[str]) -> list[ToolSpec]:
        return [self._tools[n].spec() for n in names if n in self._tools]
