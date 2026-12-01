"""HTTP API: start runs, read events, stream live events over SSE.

Public-safety rules (this API is internet-facing):
  - Callers cannot supply an agent config; unauthenticated runs only ever use the demo agent.
  - Goal length, concurrent runs, and per-client start rate are capped.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from agentos.demo import DEMO_AGENT, DemoProvider, demo_tools
from agentos.events.schema import TERMINAL_EVENTS
from agentos.events.store import EventStore
from agentos.runtime.runner import AgentRunner

HEARTBEAT_SECONDS = 15
MAX_CONCURRENT_RUNS = int(os.environ.get("MAX_CONCURRENT_RUNS", "5"))
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "10"))


class StartRun(BaseModel):
    goal: str = Field(min_length=1, max_length=500)


def create_app(store: EventStore | None = None) -> FastAPI:
    store = store or EventStore(os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///agentos.db"))
    tasks: dict[str, asyncio.Task] = {}
    starts: dict[str, deque[float]] = defaultdict(deque)

    def runner() -> AgentRunner:
        # Demo provider until real providers are configured per agent (phase 3+).
        return AgentRunner(store, DemoProvider(), demo_tools())

    def launch(run_id: str, goal: str | None = None) -> None:
        task = asyncio.create_task(
            runner().run(run_id, goal, DEMO_AGENT if goal is not None else None)
        )
        tasks[run_id] = task
        task.add_done_callback(lambda _t, rid=run_id: tasks.pop(rid, None))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await store.init()
        # Resume runs interrupted by a restart. Single-instance only until leases exist.
        for run_id in await store.unfinished_runs():
            launch(run_id)
        yield
        for task in list(tasks.values()):
            task.cancel()
        await store.close()

    app = FastAPI(title="AgentOS", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/runs", status_code=202)
    async def start_run(body: StartRun, request: Request) -> dict[str, str]:
        client = request.client.host if request.client else "unknown"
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
        launch(run_id, body.goal)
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
