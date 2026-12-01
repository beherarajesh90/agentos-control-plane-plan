"""Append-only event store (SQLite for dev, Postgres in prod) with in-process pub/sub."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    func,
    not_,
    or_,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from agentos.events.schema import TERMINAL_EVENTS, Event, EventType


class RunClosed(Exception):
    """The run already ended (terminal event); nothing may be appended after it."""


class Conflict(Exception):
    """An append lost a race or its precondition no longer holds."""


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
            # SQLite drops the timezone on read; stored values are always UTC.
            ts=self.ts if self.ts.tzinfo else self.ts.replace(tzinfo=UTC),
            type=EventType(self.type),
            payload=self.payload,
        )


class EventStore:
    def __init__(self, url: str = "sqlite+aiosqlite:///agentos.db") -> None:
        self.engine: AsyncEngine = create_async_engine(url)
        if url.startswith("sqlite"):
            # Parallel child runs write concurrently; WAL plus a busy timeout avoids
            # "database is locked" under contention.
            @event.listens_for(self.engine.sync_engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record) -> None:
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=5000")
                cur.close()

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
        precondition: Callable[[list[Event]], None] | None = None,
    ) -> Event:
        """Append one event.

        Guards (all evaluated inside the per-run lock and the same transaction):
          - RunClosed if the run's last event is terminal (nothing may follow a terminal event);
          - `precondition(events)` may raise Conflict, e.g. "no decision exists yet";
          - a unique-constraint violation (another process won the seq) becomes Conflict.
        """
        try:
            async with self._locks[run_id]:
                async with self._session.begin() as session:
                    latest = (
                        await session.execute(
                            select(EventRow.seq, EventRow.type)
                            .where(EventRow.run_id == run_id)
                            .order_by(EventRow.seq.desc())
                            .limit(1)
                        )
                    ).first()
                    if latest and EventType(latest.type) in TERMINAL_EVENTS:
                        raise RunClosed(run_id)
                    if precondition is not None:
                        rows = await session.scalars(
                            select(EventRow).where(EventRow.run_id == run_id).order_by(EventRow.seq)
                        )
                        precondition([row.to_event() for row in rows])
                    event = Event(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        run_id=run_id,
                        agent_id=agent_id,
                        parent_id=parent_id,
                        seq=(latest.seq if latest else 0) + 1,
                        type=type,
                        payload=payload or {},
                    )
                    session.add(
                        EventRow(**event.model_dump(exclude={"type"}), type=event.type.value)
                    )
        except IntegrityError as exc:
            raise Conflict(f"concurrent write to run {run_id}") from exc
        for queue in list(self._subs[run_id]):
            queue.put_nowait(event)
        return event

    async def tree_run_ids(self, tenant_id: str, root: str) -> list[str]:
        """Descendant run ids of `root` (children are `<root>.<suffix>`), oldest first."""
        async with self._session() as session:
            rows = await session.execute(
                select(EventRow.run_id, func.min(EventRow.id))
                .where(EventRow.tenant_id == tenant_id, EventRow.run_id.like(f"{root}.%"))
                .group_by(EventRow.run_id)
                .order_by(func.min(EventRow.id))
            )
            return [r for r, _ in rows.all()]

    async def get_event(self, event_id: str) -> Event | None:
        async with self._session() as session:
            row = (
                await session.scalars(select(EventRow).where(EventRow.event_id == event_id))
            ).first()
            return row.to_event() if row else None

    async def last_event(self, run_id: str) -> Event | None:
        async with self._session() as session:
            row = (
                await session.scalars(
                    select(EventRow)
                    .where(EventRow.run_id == run_id)
                    .order_by(EventRow.seq.desc())
                    .limit(1)
                )
            ).first()
            return row.to_event() if row else None

    async def query(
        self,
        tenant_id: str,
        *,
        types: list[EventType] | None = None,
        run_prefix: str | None = None,
        after_id: int = 0,
        limit: int = 100,
    ) -> list[tuple[int, Event]]:
        """Tenant-scoped scan with the global row id as a paging cursor.

        `run_prefix` selects a run tree: the run itself and its children (ids `<run>.<suffix>`).
        """
        stmt = select(EventRow).where(EventRow.tenant_id == tenant_id, EventRow.id > after_id)
        if types:
            stmt = stmt.where(EventRow.type.in_([t.value for t in types]))
        if run_prefix:
            stmt = stmt.where(
                or_(EventRow.run_id == run_prefix, EventRow.run_id.like(f"{run_prefix}.%"))
            )
        async with self._session() as session:
            rows = await session.scalars(stmt.order_by(EventRow.id).limit(limit))
            return [(row.id, row.to_event()) for row in rows]

    async def read(self, run_id: str, after_seq: int = 0) -> list[Event]:
        async with self._session() as session:
            rows = await session.scalars(
                select(EventRow)
                .where(EventRow.run_id == run_id, EventRow.seq > after_seq)
                .order_by(EventRow.seq)
            )
            return [row.to_event() for row in rows]

    async def list_runs(
        self, tenant_id: str = "default", limit: int = 50, roots_only: bool = True
    ) -> list[dict[str, Any]]:
        stmt = select(EventRow.run_id, func.min(EventRow.ts), func.max(EventRow.seq)).where(
            EventRow.tenant_id == tenant_id
        )
        if roots_only:
            stmt = stmt.where(not_(EventRow.run_id.contains(".")))  # children are `<parent>.<id>`
        async with self._session() as session:
            rows = await session.execute(
                stmt.group_by(EventRow.run_id)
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
