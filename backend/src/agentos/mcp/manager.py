"""MCP client manager: connect servers, discover tools, expose them in the ToolRegistry.

Uses the official MCP SDK (`mcp.Client`) for all protocol work. Tools are namespaced
`<server>__<tool>`; agents are granted tools by allowlist patterns (e.g. `github__*`).
All tool output is untrusted: it is size-capped here and goes through governance later.

Each connection lives in its own long-running task. The SDK uses anyio cancel scopes, which
must be entered and exited in the same task; API handlers add and remove servers from
different tasks, so the connection owner task is the only place that touches the context.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any

from mcp import Client

from agentos.runtime.tools import Tool, ToolError, ToolMeta, ToolRegistry

MAX_OUTPUT_CHARS = 20_000
# No underscores: a double underscore is the namespace separator.
_NAME = re.compile(r"^[a-zA-Z0-9-]{1,24}$")
_TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")  # Anthropic tool-name format


@dataclass
class _Server:
    task: asyncio.Task
    stop: asyncio.Event
    tools: list[str] = field(default_factory=list)


def _render(result: Any) -> str:
    parts = [getattr(b, "text", None) or f"[{getattr(b, 'type', 'content')}]" for b in result.content]
    text = "\n".join(parts)
    if len(text) > MAX_OUTPUT_CHARS:
        text = text[:MAX_OUTPUT_CHARS] + f"\n[truncated {len(text) - MAX_OUTPUT_CHARS} chars]"
    return text


class McpManager:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry
        self._servers: dict[str, _Server] = {}

    @property
    def servers(self) -> dict[str, list[str]]:
        return {name: list(s.tools) for name, s in self._servers.items()}

    async def add_server(self, name: str, target: Any) -> list[str]:
        """Connect to a server (URL, StdioServerParameters, or in-process MCPServer)."""
        if not _NAME.match(name):
            raise ValueError("server name must be 1-24 chars of letters, digits, hyphen")
        if name in self._servers:
            raise ValueError(f"server already connected: {name}")
        loop = asyncio.get_running_loop()
        ready: asyncio.Future = loop.create_future()
        stop = asyncio.Event()

        async def own_connection() -> None:
            try:
                async with Client(target) as client:
                    listed = (await client.list_tools()).tools
                    ready.set_result((client, listed))
                    await stop.wait()
            except BaseException as exc:
                if not ready.done():
                    ready.set_exception(exc)
                else:
                    raise

        task = asyncio.create_task(own_connection())
        try:
            client, listed = await ready
        except BaseException:
            await asyncio.gather(task, return_exceptions=True)
            raise
        server = _Server(task, stop)
        for t in listed:
            full = f"{name}__{t.name}"
            if not _TOOL_NAME.match(full):
                continue  # one invalid third-party name would make the whole provider request fail
            ann = getattr(t, "annotations", None)  # may be None; hints are advisory only
            meta = ToolMeta(
                read_only=getattr(ann, "read_only_hint", None),
                destructive=getattr(ann, "destructive_hint", None),
            )
            self.registry.register(
                Tool(
                    full,
                    t.description or "",
                    self._caller(client, t.name),
                    dict(t.input_schema),
                    meta,
                )
            )
            server.tools.append(full)
        self._servers[name] = server
        return list(server.tools)

    @staticmethod
    def _caller(client: Client, tool_name: str):
        async def call(arguments: dict[str, Any]) -> str:
            result = await client.call_tool(tool_name, arguments)
            text = _render(result)
            if result.is_error:
                raise ToolError(text)
            return text

        return call

    async def remove_server(self, name: str) -> None:
        server = self._servers.pop(name)
        self.registry.unregister_prefix(f"{name}__")
        server.stop.set()
        await asyncio.gather(server.task, return_exceptions=True)

    async def aclose(self) -> None:
        for name in list(self._servers):
            await self.remove_server(name)
