"""HTTP API: start runs, read events, stream live events over SSE.

Public-safety rules (this API is internet-facing):
  - Callers cannot supply an agent config; unauthenticated runs only ever use the demo agent.
  - Goal length, concurrent runs, and per-client start rate are capped.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from collections import defaultdict, deque
from contextlib import asynccontextmanager

import jsonschema
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse, StreamingResponse

from agentos.demo import DEMO_AGENT, DemoProvider, demo_tools
from agentos.events.schema import TERMINAL_EVENTS, Event, EventType
from agentos.events.store import Conflict, EventStore, RunClosed
from agentos.mcp.manager import McpManager
from agentos.mcp.server import build_platform_server
from agentos.mcp.vault import McpServerConfigs, McpServerRow, Vault, build_target
from agentos.governance.approvals import (
    AlreadyDecided,
    Expired,
    Policy,
    decision_guard,
    find_decision,
    pending_approvals,
)
from agentos.llm.openai_compat import OpenAICompatProvider
from agentos.llm.pricing import PRICING
from agentos.llm.providers import AnthropicProvider
from agentos.orchestrator.supervisor import RunSupervisor
from agentos.runtime.call_inspector import reconstruct_call
from agentos.runtime.runner import AgentConfig, AgentRunner
from agentos.runtime.tools import ToolRegistry

AUDIT_DEFAULT_TYPES = [
    EventType.TOOL_CALLED,
    EventType.TOOL_RESULT,
    EventType.APPROVAL_REQUESTED,
    EventType.APPROVAL_GRANTED,
    EventType.APPROVAL_REJECTED,
    EventType.TASK_ASSIGNED,
    EventType.TASK_COMPLETED,
    EventType.MESSAGE_SENT,
    EventType.BUDGET_EXCEEDED,
    EventType.LOOP_DETECTED,
    EventType.RUN_STARTED,
    EventType.RUN_COMPLETED,
    EventType.RUN_FAILED,
    EventType.RUN_CANCELLED,
]
DEMO_TENANT = "demo"  # public, scripted agent only
PRIVATE_TENANT = "private"  # admin-authenticated runs with real models and MCP tools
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


class AgentSpec(BaseModel):
    """Caller-supplied agent definition for admin runs. Every limit is capped server-side."""

    name: str = Field(pattern=r"^[a-zA-Z0-9-]{1,32}$")
    instructions: str = Field(max_length=4000)
    model: str = Field(max_length=64)
    tools: list[str] = Field(min_length=1, max_length=32)  # exact names or globs, e.g. fs__read_*
    max_steps: int = Field(default=10, ge=1, le=30)
    max_total_tokens: int = Field(default=100_000, ge=1000, le=200_000)
    max_cost_usd: float = Field(default=0.25, gt=0, le=1.0)
    # Includes thinking tokens on Claude models, so allow headroom (cost is still capped).
    max_tokens: int = Field(default=4096, ge=64, le=16000)
    effort: str | None = Field(default=None, pattern=r"^(low|medium|high)$")
    # Approval policy. Default is fail-closed: un-annotated tools need a human decision.
    policy: Policy = Field(default_factory=Policy)

    @field_validator("tools")
    @classmethod
    def _no_wildcard_all(cls, v: list[str]) -> list[str]:
        if any(t.strip() in {"*", ""} or len(t) > 64 for t in v):
            raise ValueError("grant specific tools; bare '*' is not allowed")
        return v


class AdminRun(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    agent: AgentSpec


class CancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    arguments: dict | None = None  # approve only: edited arguments (schema-validated)
    reason: str | None = Field(default=None, max_length=500)


class SecretIn(BaseModel):
    value: str = Field(min_length=1, max_length=8192)


SWEEP_SECONDS = 30  # how often pending approvals are checked for expiry


def create_app(
    store: EventStore | None = None, clock: Callable[[], datetime] | None = None
) -> FastAPI:
    now: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))
    store = store or EventStore(os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///agentos.db"))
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

    def provider_for(model: str):
        """Claude models go to Anthropic; everything else goes through OpenRouter."""
        return AnthropicProvider() if model.startswith("claude-") else OpenAICompatProvider()

    def runner_for(tenant: str, model: str | None = None) -> AgentRunner:
        if tenant == DEMO_TENANT:
            # Public runs: scripted provider and demo tools only. Never the admin registry.
            return AgentRunner(
                store, DemoProvider(), demo_tools(), tenant_id=DEMO_TENANT, clock=now
            )
        if tenant == PRIVATE_TENANT:
            return AgentRunner(
                store,
                provider_for(model or ""),
                registry,
                PRICING,
                tenant_id=PRIVATE_TENANT,
                strict_pricing=True,  # cost budgets must never be a silent no-op
                clock=now,
            )
        raise ValueError(f"unknown tenant: {tenant}")

    sup = RunSupervisor(store, runner_for)
    tenant_of = sup.tenant_of

    async def expire_pending() -> int:
        """Reject approvals past their deadline (as events) and wake the runs they block."""
        expired = 0
        for req in await pending_approvals(store, PRIVATE_TENANT):
            if datetime.fromisoformat(req.payload["expires_at"]) > now():
                continue
            try:
                await store.append(
                    req.run_id,
                    EventType.APPROVAL_REJECTED,
                    {"approval_id": req.event_id, "decided_by": "system", "reason": "expired"},
                    tenant_id=PRIVATE_TENANT,
                    agent_id=req.agent_id,
                    precondition=decision_guard(
                        req.event_id, grant=False, expires_at=now(), clock=now
                    ),
                )
            except (Conflict, RunClosed):
                continue  # decided or closed in the meantime
            sup.ensure_running(req.run_id, PRIVATE_TENANT)
            expired += 1
        return expired

    async def sweeper() -> None:
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            try:
                await expire_pending()
            except Exception:  # a failed sweep must never take the API down
                pass

    def launch(
        run_id: str,
        tenant: str,
        goal: str | None = None,
        config: AgentConfig | None = None,
        model: str | None = None,
    ) -> None:
        sup.ensure_running(run_id, tenant, goal, config, model)

    def admit(client: str) -> None:
        """Admission control (rate and concurrency) shared by every run entry point."""
        now = time.monotonic()
        window = starts[client]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= RATE_LIMIT_PER_MIN:
            raise HTTPException(429, "rate limit exceeded")
        if sup.root_count >= MAX_CONCURRENT_RUNS:
            raise HTTPException(429, "too many concurrent runs")
        window.append(now)

    def start_goal(goal: str, client: str) -> str:
        """Public/MCP entry point: demo agent in the demo tenant."""
        admit(client)
        run_id = uuid.uuid4().hex[:12]
        launch(run_id, DEMO_TENANT, goal, DEMO_AGENT)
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
        sweep_task = asyncio.create_task(sweeper())
        # Resume runs interrupted by a restart. Single-instance only until leases exist.
        await sup.resume_unfinished(
            {DEMO_TENANT} | ({PRIVATE_TENANT} if os.environ.get("ADMIN_TOKEN") else set())
        )
        await expire_pending()  # deadlines that passed while the API was down
        yield
        sweep_task.cancel()
        await asyncio.gather(sweep_task, return_exceptions=True)
        await sup.shutdown()
        await mcp.aclose()
        await store.close()

    app = FastAPI(title="AgentOS", lifespan=lifespan)
    app.state.supervisor = sup
    app.state.expire_pending = expire_pending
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

    async def require_tenant(run_id: str, tenant: str) -> None:
        """404 (not 403) when a run belongs to another tenant, so ids cannot be probed."""
        if await tenant_of(run_id) != tenant:
            raise HTTPException(404, "run not found")

    @app.post("/admin/runs", status_code=202, dependencies=[Depends(admin)])
    async def start_private_run(body: AdminRun, request: Request) -> dict[str, str]:
        spec = body.agent
        if spec.model not in PRICING:
            raise HTTPException(422, f"model has no pricing entry: {spec.model}")
        if not registry.resolve(spec.tools):
            raise HTTPException(422, "tool allowlist matches no connected tools")
        key_name = "ANTHROPIC_API_KEY" if spec.model.startswith("claude-") else "OPENROUTER_API_KEY"
        if not os.environ.get(key_name):
            raise HTTPException(503, f"{key_name} is not configured")
        client = request.client.host if request.client else "unknown"
        admit(client)
        run_id = uuid.uuid4().hex[:12]
        launch(run_id, PRIVATE_TENANT, body.goal, AgentConfig(**spec.model_dump()))
        return {"run_id": run_id}

    @app.post("/admin/approvals/{approval_id}/decision", dependencies=[Depends(admin)])
    async def decide_approval(approval_id: str, body: DecisionIn, request: Request) -> dict:
        req = await store.get_event(approval_id)
        # 404 (not 403) for anything that is not a private-tenant approval request.
        if req is None or req.type is not EventType.APPROVAL_REQUESTED or req.tenant_id != PRIVATE_TENANT:
            raise HTTPException(404, "approval not found")
        grant = body.decision == "approve"
        call = req.payload["call"]
        arguments = body.arguments if (grant and body.arguments is not None) else call["arguments"]
        if grant and body.arguments is not None:
            tool = registry.get(call["name"])
            if tool is None:
                raise HTTPException(409, "tool is no longer available; edits cannot be validated")
            try:
                jsonschema.validate(body.arguments, tool.input_schema)
            except jsonschema.ValidationError as exc:
                raise HTTPException(422, f"edited arguments invalid: {exc.message}") from exc
        payload = {
            "approval_id": approval_id,
            "decided_by": "admin",
            "client": request.client.host if request.client else None,
            "user_agent": (request.headers.get("user-agent") or "")[:200],
        }
        if grant:
            payload |= {"original_arguments": call["arguments"], "arguments": arguments}
        else:
            payload["reason"] = body.reason or "rejected by reviewer"
        expires = datetime.fromisoformat(req.payload["expires_at"])

        def answer_for_existing(done: Event) -> dict:
            """A decision already exists: repeat it (idempotent), or explain the conflict."""
            existing = "granted" if done.type is EventType.APPROVAL_GRANTED else "rejected"
            if done.payload.get("reason") == "expired":
                raise HTTPException(410, "approval expired")  # one expired state
            if existing == ("granted" if grant else "rejected"):
                return {"approval_id": approval_id, "status": existing}
            raise HTTPException(409, f"already {existing}")

        # Decided already (even if the run has since ended): answer from the log.
        prior = find_decision(await store.read(req.run_id), approval_id)
        if prior is not None:
            return answer_for_existing(prior)
        try:
            await store.append(
                req.run_id,
                EventType.APPROVAL_GRANTED if grant else EventType.APPROVAL_REJECTED,
                payload,
                tenant_id=PRIVATE_TENANT,
                agent_id=req.agent_id,
                precondition=decision_guard(approval_id, grant=grant, expires_at=expires, clock=now),
            )
        except RunClosed as exc:
            raise HTTPException(409, "run already ended") from exc
        except AlreadyDecided as done:  # lost a race to a concurrent decision
            return answer_for_existing(done.decision)
        except Expired as exc:
            await expire_pending()  # record the system rejection and wake the run
            raise HTTPException(410, "approval expired") from exc
        sup.ensure_running(req.run_id, PRIVATE_TENANT)
        return {"approval_id": approval_id, "status": "granted" if grant else "rejected"}

    async def call_detail(run_id: str, event_id: str) -> dict:
        try:
            return reconstruct_call(await store.read(run_id), event_id)
        except KeyError as exc:
            raise HTTPException(404, "call not found") from exc

    @app.get("/admin/runs/{run_id}/calls/{event_id}", dependencies=[Depends(admin)])
    async def private_call(run_id: str, event_id: str) -> dict:
        """The exact request reconstructed for one recorded model call, plus its response."""
        await require_tenant(run_id, PRIVATE_TENANT)
        return await call_detail(run_id, event_id)

    @app.get("/runs/{run_id}/calls/{event_id}")
    async def demo_call(run_id: str, event_id: str) -> dict:
        await require_tenant(run_id, DEMO_TENANT)
        return await call_detail(run_id, event_id)

    @app.get("/admin/approvals", dependencies=[Depends(admin)])
    async def list_approvals(status: Literal["pending"] = "pending") -> list[dict]:
        """The inbox: approval requests still awaiting a human (a query over the log)."""
        out = []
        for e in await pending_approvals(store, PRIVATE_TENANT):
            p = e.payload
            out.append(
                {
                    "approval_id": e.event_id,
                    "run_id": e.run_id,
                    "root_run_id": e.run_id.split(".")[0],
                    "agent": e.agent_id,
                    "tool": p["call"]["name"],
                    "arguments": p["call"]["arguments"],
                    "policy": p["policy"],
                    "recent_flags": p.get("context", {}).get("recent_flags", []),
                    "requested_at": e.ts.isoformat(),
                    "expires_at": p["expires_at"],
                }
            )
        return out

    @app.get("/admin/audit", dependencies=[Depends(admin)])
    async def audit(
        run_id: str | None = None,
        types: str | None = None,
        after_id: int = 0,
        limit: int = Query(default=100, ge=1, le=500),
        include_content: bool = False,
        format: Literal["json", "jsonl"] = "json",
    ):
        """Who did what and why: a tenant-scoped query over events, optionally for one run tree.

        Tool output is summarized (size, sha256, flags) unless include_content is set, so the
        audit trail can be shared without leaking what the tools returned.
        """
        wanted = AUDIT_DEFAULT_TYPES
        if types:
            try:
                wanted = [EventType(t) for t in types.split(",") if t]
            except ValueError as exc:
                raise HTTPException(422, f"unknown event type: {exc}") from exc
        rows = await store.query(
            PRIVATE_TENANT, types=wanted, run_prefix=run_id, after_id=after_id, limit=limit
        )
        items = []
        for row_id, e in rows:
            payload = dict(e.payload)
            if e.type is EventType.TOOL_RESULT and not include_content:
                text = str(payload.pop("content", ""))
                payload["content_summary"] = {
                    "size": len(text),
                    "sha256": hashlib.sha256(text.encode()).hexdigest(),
                }
            items.append(
                {
                    "id": row_id,
                    "ts": e.ts.isoformat(),
                    "run_id": e.run_id,
                    "agent": e.agent_id,
                    "type": e.type.value,
                    "payload": payload,
                }
            )
        next_id = rows[-1][0] if len(rows) == limit else None
        if format == "jsonl":
            return PlainTextResponse("\n".join(json.dumps(i) for i in items))
        return {"items": items, "next_after_id": next_id}

    @app.post("/admin/runs/{run_id}/cancel", status_code=202, dependencies=[Depends(admin)])
    async def cancel_run(run_id: str, body: CancelIn | None = None) -> dict:
        await require_tenant(run_id, PRIVATE_TENANT)
        last = await store.last_event(run_id)
        if last is not None and last.type in TERMINAL_EVENTS:
            raise HTTPException(409, "run already ended")
        cancelled = await sup.cancel(
            run_id, PRIVATE_TENANT, by="admin", reason=body.reason if body else None
        )
        if not cancelled:
            raise HTTPException(409, "run already ended")
        return {"cancelled": cancelled}

    @app.get("/admin/runs", dependencies=[Depends(admin)])
    async def list_private_runs() -> list[dict]:
        return await store.list_runs(PRIVATE_TENANT)

    @app.get("/admin/runs/{run_id}/events", dependencies=[Depends(admin)])
    async def private_events(run_id: str, after_seq: int = 0) -> list[dict]:
        await require_tenant(run_id, PRIVATE_TENANT)
        return [e.model_dump(mode="json") for e in await store.read(run_id, after_seq)]

    @app.get("/admin/runs/{run_id}/stream", dependencies=[Depends(admin)])
    async def private_stream(run_id: str, request: Request, after_seq: int = 0):
        await require_tenant(run_id, PRIVATE_TENANT)
        return sse(run_id, request, after_seq)

    @app.get("/runs")
    async def list_runs() -> list[dict]:
        return await store.list_runs(DEMO_TENANT)

    @app.get("/runs/{run_id}/events")
    async def events(run_id: str, after_seq: int = 0) -> list[dict]:
        await require_tenant(run_id, DEMO_TENANT)
        return [e.model_dump(mode="json") for e in await store.read(run_id, after_seq)]

    @app.get("/runs/{run_id}/stream")
    async def stream(run_id: str, request: Request, after_seq: int = 0):
        await require_tenant(run_id, DEMO_TENANT)
        return sse(run_id, request, after_seq)

    def sse(run_id: str, request: Request, after_seq: int) -> StreamingResponse:
        # EventSource reconnects send Last-Event-ID; resume from there.
        last_id = request.headers.get("last-event-id")
        if last_id and last_id.isdigit():
            after_seq = max(after_seq, int(last_id))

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
