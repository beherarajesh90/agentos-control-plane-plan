"""Tool registry. MCP-discovered tools register here too (see agentos.mcp.manager)."""

from __future__ import annotations

import fnmatch
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from agentos.llm.base import ToolSpec

ToolFn = Callable[[dict[str, Any]], str | Awaitable[str]]


class ToolError(Exception):
    """Raised by a tool to report a failure the model should see (becomes an error result)."""


@dataclass
class ToolMeta:
    """Hints used by approval policy. None means unknown, which is treated as not safe."""

    read_only: bool | None = None
    destructive: bool | None = None


@dataclass
class Tool:
    name: str
    description: str
    fn: ToolFn
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    meta: ToolMeta = field(default_factory=ToolMeta)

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

    def unregister_prefix(self, prefix: str) -> None:
        for name in [n for n in self._tools if n.startswith(prefix)]:
            del self._tools[name]

    def resolve(self, patterns: list[str]) -> list[str]:
        """Expand allowlist patterns (exact names or globs like `github__*`) to tool names."""
        return [n for n in self._tools if any(fnmatch.fnmatchcase(n, p) for p in patterns)]

    def specs(self, patterns: list[str]) -> list[ToolSpec]:
        return [self._tools[n].spec() for n in self.resolve(patterns)]
