"""Approval policy: which tool calls run freely, which need a human, which are denied.

Precedence (most restrictive wins): any matching `deny` rule, then any `require` rule, then any
`allow` rule. With no matching rule the default is fail-closed: a tool annotated read-only by its
MCP server runs freely (when the policy trusts hints); everything else needs approval.
Explicit rules always beat hints, so an admin rule cannot be overridden by a server's annotations.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agentos.events.schema import TERMINAL_EVENTS, Event, EventType
from agentos.events.store import Conflict, EventStore
from agentos.runtime.tools import ToolMeta

Action = Literal["allow", "require", "deny"]


class ApprovalRule(BaseModel):
    match: str = Field(max_length=64)  # exact tool name or glob, e.g. `fs__write_*`
    action: Action
    ttl_s: int | None = Field(default=None, ge=1, le=7 * 86400)


class Policy(BaseModel):
    rules: list[ApprovalRule] = Field(default_factory=list, max_length=64)
    trust_read_only_hints: bool = True
    approval_ttl_s: int = Field(default=86400, ge=1, le=7 * 86400)  # request lifetime


@dataclass(frozen=True)
class Decision:
    action: Action
    rule: str | None  # the matching rule's pattern, if any
    source: Literal["rule", "hint", "default"]
    ttl_s: int | None = None


def classify(tool_name: str, meta: ToolMeta | None, policy: Policy) -> Decision:
    matching = [r for r in policy.rules if fnmatch.fnmatchcase(tool_name, r.match)]
    for action in ("deny", "require", "allow"):
        hit = next((r for r in matching if r.action == action), None)
        if hit:
            return Decision(action, hit.match, "rule", hit.ttl_s)
    if policy.trust_read_only_hints and meta is not None and meta.read_only is True:
        return Decision("allow", None, "hint")
    return Decision("require", None, "default")


# ---- decision helpers (used by the API and the expiry sweeper) --------------------------------


class AlreadyDecided(Conflict):
    def __init__(self, decision: Event) -> None:
        super().__init__("approval already decided")
        self.decision = decision


class Expired(Conflict):
    """The request's deadline passed before a grant could be recorded."""


def find_decision(events: list[Event], approval_id: str) -> Event | None:
    for e in events:
        if (
            e.type in (EventType.APPROVAL_GRANTED, EventType.APPROVAL_REJECTED)
            and e.payload.get("approval_id") == approval_id
        ):
            return e
    return None


def decision_guard(
    approval_id: str, *, grant: bool, expires_at: datetime, clock: Callable[[], datetime]
) -> Callable[[list[Event]], None]:
    """Append precondition: no decision yet, and a grant must not be late.

    Evaluated inside the store's per-run lock and transaction, so concurrent decisions cannot
    both succeed and the clock is read at the moment of writing.
    """

    def guard(events: list[Event]) -> None:
        existing = find_decision(events, approval_id)
        if existing is not None:
            raise AlreadyDecided(existing)
        if grant and clock() > expires_at:
            raise Expired("approval expired")

    return guard


_PAGE = 1000


async def pending_approvals(store: EventStore, tenant: str) -> list[Event]:
    """ApprovalRequested events still awaiting a human (a query over the log, no projection).

    Requests whose run already ended are excluded: they can never be decided (the store
    refuses appends after a terminal event), so listing them would only mislead the inbox and
    make the sweeper retry forever.
    """
    types = [
        EventType.APPROVAL_REQUESTED,
        EventType.APPROVAL_GRANTED,
        EventType.APPROVAL_REJECTED,
        *TERMINAL_EVENTS,
    ]
    requests: list[Event] = []
    decided: set[str] = set()
    closed: set[str] = set()
    cursor = 0
    while True:  # page by the global row id so nothing is silently dropped past a limit
        rows = await store.query(tenant, types=types, after_id=cursor, limit=_PAGE)
        for row_id, e in rows:
            cursor = row_id
            if e.type is EventType.APPROVAL_REQUESTED:
                requests.append(e)
            elif e.type in TERMINAL_EVENTS:
                closed.add(e.run_id)
            else:
                decided.add(e.payload.get("approval_id"))
        if len(rows) < _PAGE:
            break
    return [e for e in requests if e.event_id not in decided and e.run_id not in closed]
