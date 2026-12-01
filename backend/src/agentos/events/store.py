"""Append-only event store (SQLite for dev, Postgres in prod) with in-process pub/sub."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Integer, String, UniqueConstraint, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from agentos.events.schema import TERMINAL_EVENTS, Event, EventType


class Base(DeclarativeBase):
    pass


class EventRow(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_events_run_seq"),
        Index("ix_events_tenant_run", "tenant_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(32), unique=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[str] = mapped_column(String(64))
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parent_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    seq: Mapped[int] = mapped_column(Integer)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)

    def to_event(self) -> Event:
        return Event(
            event_id=self.event_id,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            run_id=self.run_id,
            agent_id=self.agent_id,
            parent_id=self.parent_id,
            seq=self.seq,
            ts=self.ts,
            type=EventType(self.type),
            payload=self.payload,
        )


class EventStore:
    def __init__(self, url: str = "sqlite+aiosqlite:///agentos.db") -> None:
        self.engine: AsyncEngine = create_async_engine(url)
        self._session = async_sessionmaker(self.engine, expire_on_commit=False)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._subs: dict[str, set[asyncio.Queue[Event]]] = defaultdict(set)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()

    async def append(
        self,
        run_id: str,
        type: EventType,
        payload: dict[str, Any] | None = None,
        *,
        tenant_id: str = "default",
        user_id: str = "local",
        agent_id: str | None = None,
        parent_id: str | None = None,
    ) -> Event:
        # Per-run lock gives gapless seq in-process; the unique constraint is the backstop
        # when several workers write the same run (the job engine leases runs to one worker).
        async with self._locks[run_id]:
            async with self._session.begin() as session:
                last = await session.scalar(
                    select(func.max(EventRow.seq)).where(EventRow.run_id == run_id)
                )
                event = Event(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    run_id=run_id,
                    agent_id=agent_id,
                    parent_id=parent_id,
                    seq=(last or 0) + 1,
                    type=type,
                    payload=payload or {},
                )
                session.add(
                    EventRow(**event.model_dump(exclude={"type"}), type=event.type.value)
                )
        for queue in list(self._subs[run_id]):
            queue.put_nowait(event)
        return event

    async def read(self, run_id: str, after_seq: int = 0) -> list[Event]:
        async with self._session() as session:
            rows = await session.scalars(
                select(EventRow)
                .where(EventRow.run_id == run_id, EventRow.seq > after_seq)
                .order_by(EventRow.seq)
            )
            return [row.to_event() for row in rows]

    async def list_runs(self, tenant_id: str = "default", limit: int = 50) -> list[dict[str, Any]]:
        async with self._session() as session:
            rows = await session.execute(
                select(
                    EventRow.run_id,
                    func.min(EventRow.ts),
                    func.max(EventRow.seq),
                )
                .where(EventRow.tenant_id == tenant_id)
                .group_by(EventRow.run_id)
                .order_by(func.min(EventRow.ts).desc())
                .limit(limit)
            )
            return [
                {"run_id": r, "started_at": ts, "events": n} for r, ts, n in rows.all()
            ]

    async def unfinished_runs(self) -> list[str]:
        """Runs whose latest event is not terminal (candidates for resume after a restart)."""
        async with self._session() as session:
            terminal = select(EventRow.run_id).where(
                EventRow.type.in_([t.value for t in TERMINAL_EVENTS])
            )
            rows = await session.scalars(
                select(EventRow.run_id).where(EventRow.run_id.not_in(terminal)).distinct()
            )
            return list(rows)

    async def subscribe(self, run_id: str, after_seq: int = 0) -> AsyncIterator[Event]:
        """Replay events after `after_seq`, then stream new ones (basis for the SSE endpoint)."""
        queue: asyncio.Queue[Event] = asyncio.Queue()
        self._subs[run_id].add(queue)
        try:
            seen = after_seq
            for event in await self.read(run_id, after_seq):
                seen = event.seq
                yield event
            while True:
                event = await queue.get()
                if event.seq > seen:
                    seen = event.seq
                    yield event
        finally:
            self._subs[run_id].discard(queue)
