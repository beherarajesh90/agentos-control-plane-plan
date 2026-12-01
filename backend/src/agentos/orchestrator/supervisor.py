"""RunSupervisor: owns the in-process tasks that drive runs.

Invariants:
  - at most one task per run (two runners on one run would duplicate side effects);
  - a wake-up that arrives while a run's task is finishing is never lost: the task loops once
    more instead of exiting (the check of `_rerun` and the removal from `active` happen with no
    `await` in between, so no wake-up can slip through);
  - shutdown cancels tasks without appending `RunCancelled`, so interrupted runs resume on the
    next start (only an explicit user cancel is terminal).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from agentos.events.schema import TERMINAL_EVENTS, EventType
from agentos.events.store import EventStore, RunClosed
from agentos.runtime.runner import AgentConfig, AgentRunner, rebuild

log = logging.getLogger("agentos.supervisor")

RunnerFactory = Callable[[str, str | None], AgentRunner]  # (tenant, model) -> runner


class RunSupervisor:
    def __init__(self, store: EventStore, runner_factory: RunnerFactory) -> None:
        self.store = store
        self.runner_factory = runner_factory
        self.active: dict[str, asyncio.Task] = {}
        self._rerun: set[str] = set()
        self._tenants: dict[str, str] = {}

    @property
    def root_count(self) -> int:
        """Admission control counts root runs only; children are bounded by fan-out caps."""
        return sum(1 for rid in self.active if "." not in rid)

    def ensure_running(
        self,
        run_id: str,
        tenant: str,
        goal: str | None = None,
        config: AgentConfig | None = None,
        model: str | None = None,
    ) -> None:
        """Start the run's task, or ask the existing one to take another pass over the log."""
        self._tenants[run_id] = tenant
        if run_id in self.active:
            self._rerun.add(run_id)
            return
        self.active[run_id] = asyncio.create_task(
            self._drive(run_id, tenant, goal, config, model or (config.model if config else None))
        )

    async def _drive(
        self,
        run_id: str,
        tenant: str,
        goal: str | None,
        config: AgentConfig | None,
        model: str | None,
    ) -> None:
        try:
            while True:
                self._rerun.discard(run_id)
                if model is None and config is None:
                    # A wake-up (approval, expiry) carries no model: read it from RunStarted,
                    # otherwise a Claude run would be sent to the wrong provider.
                    first = await self.store.read(run_id)
                    if first:
                        model = (first[0].payload.get("agent") or {}).get("model")
                try:
                    await self.runner_factory(tenant, model).run(run_id, goal, config)
                except RunClosed:
                    pass  # cancelled or finished underneath us; nothing more to do
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("run %s crashed", run_id)
                goal = config = None  # later passes resume from the log
                # No await between this check and the removal below.
                if run_id not in self._rerun:
                    return
        finally:
            self.active.pop(run_id, None)
            self._tenants.pop(run_id, None)

    async def tenant_of(self, run_id: str) -> str | None:
        if run_id in self._tenants:
            return self._tenants[run_id]
        first = await self.store.read(run_id)
        return first[0].tenant_id if first else None

    async def resume_unfinished(self, tenants: set[str]) -> None:
        """Resume runs interrupted by a restart (single instance only until leases exist)."""
        for run_id in await self.store.unfinished_runs():
            events = await self.store.read(run_id)
            if not events or events[0].tenant_id not in tenants:
                continue
            model = (events[0].payload.get("agent") or {}).get("model")
            try:
                self.ensure_running(run_id, events[0].tenant_id, model=model)
            except Exception:  # e.g. missing provider key: leave the run for a later start
                log.exception("could not resume %s", run_id)

    async def cancel(
        self, run_id: str, tenant: str, *, by: str, reason: str | None = None
    ) -> list[str]:
        """User cancel: end the run and every unfinished descendant. Returns the cancelled ids.

        The terminal event is appended first, so any append still in flight from the runner is
        refused (`RunClosed`) and nothing can follow `RunCancelled`; the task is cancelled after.
        """
        cancelled: list[str] = []
        for rid in [run_id, *await self.store.tree_run_ids(tenant, run_id)]:
            events = await self.store.read(rid)
            if not events or events[-1].type in TERMINAL_EVENTS:
                continue
            try:
                state = rebuild(events)
                cost, tokens = state.total_cost_usd, state.total_tokens
            except Exception:  # cancelling must always work, even on a log we cannot fold
                cost, tokens = 0.0, 0
            try:
                await self.store.append(
                    rid,
                    EventType.RUN_CANCELLED,
                    {
                        "by": by,
                        "reason": reason if rid == run_id else "parent cancelled",
                        "total_cost_usd": cost,
                        "total_tokens": tokens,
                    },
                    tenant_id=tenant,
                    agent_id=events[0].agent_id,
                )
            except RunClosed:
                continue  # finished underneath us
            cancelled.append(rid)
            task = self.active.get(rid)
            if task is not None:
                task.cancel()
        return cancelled

    async def shutdown(self) -> None:
        running = list(self.active.values())
        for task in running:
            task.cancel()
        # Wait so no task still holds a DB connection when the engine closes.
        await asyncio.gather(*running, return_exceptions=True)
        # A task cancelled before its first step never runs its `finally`, so clear explicitly.
        self.active.clear()
        self._rerun.clear()
        self._tenants.clear()
