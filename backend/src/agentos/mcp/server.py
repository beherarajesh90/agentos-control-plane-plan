"""AgentOS as an MCP server: other MCP clients (Claude Desktop, Claude Code) can start runs
and read status. Read-mostly by design; mounted behind the admin token.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

from agentos.events.schema import TERMINAL_EVENTS
from agentos.events.store import EventStore


def build_platform_server(store: EventStore, launch: Callable[[str], str]) -> MCPServer:
    """`launch(goal)` starts a run and returns its id (the API owns concurrency limits)."""
    srv = MCPServer("agentos", instructions="Start and inspect AgentOS agent runs.")

    @srv.tool()
    async def start_run(goal: str) -> str:
        """Start an agent run for the given goal and return its run_id."""
        if not 0 < len(goal) <= 500:
            raise ValueError("goal must be 1-500 characters")
        return launch(goal)

    @srv.tool()
    async def list_runs() -> list[dict[str, Any]]:
        """List recent runs with event counts."""
        runs = [r for t in ("demo", "private") for r in await store.list_runs(t)]
        return [
            {"run_id": r["run_id"], "events": r["events"], "started_at": str(r["started_at"])}
            for r in sorted(runs, key=lambda r: r["started_at"], reverse=True)
        ]

    @srv.tool()
    async def get_run(run_id: str) -> dict[str, Any]:
        """Get a run's status, final answer, and event type timeline."""
        events = await store.read(run_id)
        if not events:
            raise ValueError("run not found")
        last = events[-1]
        status = (
            "failed"
            if last.type.value == "RunFailed"
            else "completed"
            if last.type in TERMINAL_EVENTS
            else "running"
        )
        return {
            "run_id": run_id,
            "status": status,
            "result": last.payload.get("text") or last.payload.get("reason"),
            "timeline": [e.type.value for e in events],
        }

    return srv
