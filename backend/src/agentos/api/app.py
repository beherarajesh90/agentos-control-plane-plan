"""HTTP API: start runs, read events, stream live events over SSE."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from starlette.responses import StreamingResponse

from agentos.demo import DEMO_AGENT, DemoProvider, demo_tools
from agentos.events.schema import TERMINAL_EVENTS
from agentos.events.store import EventStore
from agentos.runtime.runner import AgentConfig, AgentRunner


class StartRun(BaseModel):
    goal: str
    agent: AgentConfig | None = None


def create_app(store: EventStore | None = None) -> FastAPI:
    store = store or EventStore(os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///agentos.db"))
    tasks: set[asyncio.Task] = set()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await store.init()
        yield
        await store.close()

    app = FastAPI(title="AgentOS", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def runner() -> AgentRunner:
        # Demo provider until real providers are configured per agent (phase 3+).
        return AgentRunner(store, DemoProvider(), demo_tools())

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/runs", status_code=202)
    async def start_run(body: StartRun) -> dict[str, str]:
        run_id = uuid.uuid4().hex[:12]
        task = asyncio.create_task(runner().run(run_id, body.goal, body.agent or DEMO_AGENT))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"run_id": run_id}

    @app.get("/runs")
    async def list_runs() -> list[dict]:
        return await store.list_runs()

    @app.get("/runs/{run_id}/events")
    async def events(run_id: str, after_seq: int = 0) -> list[dict]:
        evs = await store.read(run_id, after_seq)
        if not evs and after_seq == 0:
            raise HTTPException(404, "run not found")
        return [e.model_dump(mode="json") for e in evs]

    @app.get("/runs/{run_id}/stream")
    async def stream(run_id: str) -> StreamingResponse:
        async def gen():
            async for e in store.subscribe(run_id):
                yield f"id: {e.seq}\nevent: {e.type.value}\ndata: {json.dumps(e.model_dump(mode='json'))}\n\n"
                if e.type in TERMINAL_EVENTS:
                    return

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app


app = create_app()
