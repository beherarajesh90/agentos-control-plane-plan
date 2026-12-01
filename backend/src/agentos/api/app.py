"""HTTP API: start runs, read events, stream live events over SSE.

Public-safety rules (this API is internet-facing):
  - Callers cannot supply an agent config; unauthenticated runs only ever use the demo agent.
  - Goal length, concurrent runs, and per-client start rate are capped.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse, StreamingResponse

from agentos.demo import DEMO_AGENT, DemoProvider, demo_tools
from agentos.events.schema import TERMINAL_EVENTS
from agentos.events.store import EventStore
from agentos.mcp.manager import McpManager
from agentos.mcp.server import build_platform_server
from agentos.mcp.vault import McpServerConfigs, McpServerRow, Vault, build_target
from agentos.runtime.runner import AgentRunner
from agentos.runtime.tools import ToolRegistry

HEARTBEAT_SECONDS = 15
MAX_CONCURRENT_RUNS = int(os.environ.get("MAX_CONCURRENT_RUNS", "5"))
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "10"))


class AdminOnly:
    """ASGI guard for mounted sub-apps (FastAPI dependencies do not apply to mounts)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            token = os.environ.get("ADMIN_TOKEN")
            headers = dict(scope["headers"])
            supplied = headers.get(b"authorization", b"").decode().removeprefix("Bearer ")
            if not token:
                await PlainTextResponse("admin API disabled", status_code=403)(scope, receive, send)
                return
            if not secrets.compare_digest(supplied.encode(), token.encode()):
                await PlainTextResponse("invalid admin token", status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class StartRun(BaseModel):
    goal: str = Field(min_length=1, max_length=500)


class McpServerIn(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9-]{1,24}$")
    transport: str = Field(pattern=r"^(stdio|http)$")
    command: str | None = Field(default=None, max_length=512)
    args: list[str] = Field(default_factory=list, max_length=32)
    url: str | None = Field(default=None, max_length=1024)
    env: dict[str, str] = Field(default_factory=dict)  # values may use ${secret:NAME}


class SecretIn(BaseModel):
    value: str = Field(min_length=1, max_length=8192)


def create_app(store: EventStore | None = None) -> FastAPI:
    store = store or EventStore(os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///agentos.db"))
    tasks: dict[str, asyncio.Task] = {}
    starts: dict[str, deque[float]] = defaultdict(deque)
    registry = ToolRegistry()  # admin-connected MCP tools; demo runs can never reach them
    mcp = McpManager(registry)
    vault: Vault | None = None
    configs = McpServerConfigs(store)

    def admin(authorization: str | None = Header(default=None)) -> None:
        """Admin endpoints can launch subprocesses and store secrets: disabled without a token."""
        token = os.environ.get("ADMIN_TOKEN")
        if not token:
            raise HTTPException(403, "admin API disabled (set ADMIN_TOKEN)")
        supplied = (authorization or "").removeprefix("Bearer ")
        if not secrets.compare_digest(supplied.encode(), token.encode()):
            raise HTTPException(401, "invalid admin token")

    def get_vault() -> Vault:
        nonlocal vault
        if vault is None:
            vault = Vault(store)
        return vault

    def runner() -> AgentRunner:
        # Demo provider until real providers are configured per agent (phase 3+).
        return AgentRunner(store, DemoProvider(), demo_tools())

    def launch(run_id: str, goal: str | None = None) -> None:
        task = asyncio.create_task(
            runner().run(run_id, goal, DEMO_AGENT if goal is not None else None)
        )
        tasks[run_id] = task
        task.add_done_callback(lambda _t, rid=run_id: tasks.pop(rid, None))

    def start_goal(goal: str, client: str) -> str:
        """Admission control shared by REST and MCP entry points."""
        now = time.monotonic()
        window = starts[client]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= RATE_LIMIT_PER_MIN:
            raise HTTPException(429, "rate limit exceeded")
        if len(tasks) >= MAX_CONCURRENT_RUNS:
            raise HTTPException(429, "too many concurrent runs")
        window.append(now)
        run_id = uuid.uuid4().hex[:12]
        launch(run_id, goal)
        return run_id

    def mcp_launch(goal: str) -> str:
        try:
            return start_goal(goal, "mcp")
        except HTTPException as exc:
            raise ValueError(str(exc.detail)) from exc

    platform = build_platform_server(store, mcp_launch)
    # DNS-rebinding protection stays on; list the public hostname(s) in MCP_ALLOWED_HOSTS.
    allowed_hosts = ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"] + [
        h for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h
    ]
    platform_app = AdminOnly(
        platform.streamable_http_app(
            streamable_http_path="/",
            transport_security=TransportSecuritySettings(allowed_hosts=allowed_hosts),
        )
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # anyio cancel scopes must be entered/exited in one task: give the MCP session manager
        # its own owner task so lifespan setup and teardown may run in different tasks.
        ready, stop = asyncio.Event(), asyncio.Event()

        async def own_session_manager() -> None:
            async with platform.session_manager.run():
                ready.set()
                await stop.wait()

        owner = asyncio.create_task(own_session_manager())
        await ready.wait()
        try:
            async with _lifespan():
                yield
        finally:
            stop.set()
            await asyncio.gather(owner, return_exceptions=True)

    @asynccontextmanager
    async def _lifespan():
        await store.init()
        if os.environ.get("ADMIN_TOKEN"):
            for row in await configs.all():  # reconnect saved MCP servers
                try:
                    await mcp.add_server(row.name, await build_target(row, get_vault()))
                except Exception:  # one bad server must not stop the API
                    pass
        # Resume runs interrupted by a restart. Single-instance only until leases exist.
        for run_id in await store.unfinished_runs():
            launch(run_id)
        yield
        running = list(tasks.values())
        for task in running:
            task.cancel()
        # Wait for cancellation so no task still holds a DB connection when the engine closes.
        await asyncio.gather(*running, return_exceptions=True)
        await mcp.aclose()
        await store.close()

    app = FastAPI(title="AgentOS", lifespan=lifespan)
    app.mount("/mcp", platform_app)  # AgentOS as an MCP server, admin token required
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.put("/admin/secrets/{name}", status_code=204, dependencies=[Depends(admin)])
    async def put_secret(name: str, body: SecretIn) -> None:
        if not name.replace("_", "").isalnum() or len(name) > 64:
            raise HTTPException(422, "invalid secret name")
        await get_vault().set(name, body.value)

    @app.get("/admin/secrets", dependencies=[Depends(admin)])
    async def list_secrets() -> list[str]:
        return await get_vault().names()  # names only, never values

    @app.delete("/admin/secrets/{name}", status_code=204, dependencies=[Depends(admin)])
    async def delete_secret(name: str) -> None:
        await get_vault().delete(name)

    @app.post("/admin/mcp/servers", status_code=201, dependencies=[Depends(admin)])
    async def add_mcp_server(body: McpServerIn) -> dict:
        if body.transport == "stdio" and not body.command:
            raise HTTPException(422, "stdio server needs a command")
        if body.transport == "http" and not body.url:
            raise HTTPException(422, "http server needs a url")
        row = McpServerRow(**body.model_dump())
        try:
            tools = await mcp.add_server(body.name, await build_target(row, get_vault()))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, f"could not connect: {type(exc).__name__}") from exc
        await configs.save(row)
        return {"name": body.name, "tools": tools}

    @app.get("/admin/mcp/servers", dependencies=[Depends(admin)])
    async def list_mcp_servers() -> dict[str, list[str]]:
        return mcp.servers

    @app.delete("/admin/mcp/servers/{name}", status_code=204, dependencies=[Depends(admin)])
    async def remove_mcp_server(name: str) -> None:
        if name not in mcp.servers:
            raise HTTPException(404, "server not connected")
        await mcp.remove_server(name)
        await configs.delete(name)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/runs", status_code=202)
    async def start_run(body: StartRun, request: Request) -> dict[str, str]:
        client = request.client.host if request.client else "unknown"
        run_id = start_goal(body.goal, client)
        return {"run_id": run_id}

    @app.get("/runs")
    async def list_runs() -> list[dict]:
        return await store.list_runs()

    @app.get("/runs/{run_id}/events")
    async def events(run_id: str, after_seq: int = 0) -> list[dict]:
        evs = await store.read(run_id, after_seq)
        if not evs and after_seq == 0 and run_id not in tasks:
            raise HTTPException(404, "run not found")
        return [e.model_dump(mode="json") for e in evs]

    @app.get("/runs/{run_id}/stream")
    async def stream(run_id: str, request: Request, after_seq: int = 0) -> StreamingResponse:
        # EventSource reconnects send Last-Event-ID; resume from there.
        last_id = request.headers.get("last-event-id")
        if last_id and last_id.isdigit():
            after_seq = max(after_seq, int(last_id))
        if run_id not in tasks and not await store.read(run_id, 0):
            raise HTTPException(404, "run not found")

        async def gen():
            it = store.subscribe(run_id, after_seq).__aiter__()
            pending: asyncio.Task | None = None
            try:
                while True:
                    pending = pending or asyncio.ensure_future(it.__anext__())
                    done, _ = await asyncio.wait({pending}, timeout=HEARTBEAT_SECONDS)
                    if not done:
                        yield ": ping\n\n"  # keeps proxies from closing an idle stream
                        continue
                    e = pending.result()
                    pending = None
                    yield (
                        f"id: {e.seq}\nevent: {e.type.value}\n"
                        f"data: {json.dumps(e.model_dump(mode='json'))}\n\n"
                    )
                    if e.type in TERMINAL_EVENTS:
                        return
            finally:
                if pending:
                    pending.cancel()
                await it.aclose()

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


app = create_app()
