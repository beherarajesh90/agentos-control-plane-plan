import asyncio

import pytest
from mcp import Client

from agentos.events.schema import EventType
from agentos.mcp.server import build_platform_server


async def test_platform_server_start_list_get(store):
    started: list[str] = []

    def launch(goal: str) -> str:
        started.append(goal)
        run_id = f"r{len(started)}"
        asyncio.get_running_loop().create_task(_finish(store, run_id))
        return run_id

    async with Client(build_platform_server(store, launch)) as c:
        run_id = (await c.call_tool("start_run", {"goal": "do it"})).content[0].text
        assert run_id == "r1" and started == ["do it"]
        await asyncio.sleep(0.2)
        got = (await c.call_tool("get_run", {"run_id": run_id})).structured_content
        assert got["status"] == "completed" and got["result"] == "42"
        listed = (await c.call_tool("list_runs", {})).structured_content
        assert listed["result"][0]["run_id"] == "r1"


async def test_get_unknown_run_is_error(store):
    async with Client(build_platform_server(store, lambda g: "x")) as c:
        res = await c.call_tool("get_run", {"run_id": "nope"})
        assert res.is_error


async def test_start_run_rejects_long_goal(store):
    async with Client(build_platform_server(store, lambda g: "x")) as c:
        assert (await c.call_tool("start_run", {"goal": "g" * 501})).is_error


async def _finish(store, run_id):
    await store.append(run_id, EventType.RUN_STARTED, {}, tenant_id="demo")
    await store.append(run_id, EventType.RUN_COMPLETED, {"text": "42"}, tenant_id="demo")
