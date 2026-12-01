"""Event model. Every agent action is an append-only event; all views derive from the log."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EventType(StrEnum):
    RUN_STARTED = "RunStarted"
    STEP_STARTED = "StepStarted"
    LLM_CALLED = "LLMCalled"
    TOOL_CALLED = "ToolCalled"
    TOOL_RESULT = "ToolResult"
    MESSAGE_SENT = "MessageSent"
    TASK_ASSIGNED = "TaskAssigned"
    APPROVAL_REQUESTED = "ApprovalRequested"
    APPROVAL_GRANTED = "ApprovalGranted"
    APPROVAL_REJECTED = "ApprovalRejected"
    BUDGET_EXCEEDED = "BudgetExceeded"
    LOOP_DETECTED = "LoopDetected"
    RUN_COMPLETED = "RunCompleted"
    RUN_FAILED = "RunFailed"
    RUN_CANCELLED = "RunCancelled"
    PLAN_CREATED = "PlanCreated"
    TASK_COMPLETED = "TaskCompleted"


TERMINAL_EVENTS = {EventType.RUN_COMPLETED, EventType.RUN_FAILED, EventType.RUN_CANCELLED}


def _now() -> datetime:
    return datetime.now(UTC)


class Event(BaseModel):
    """One immutable fact. `seq` is the per-run ordering; tenancy fields exist from day one."""

    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    tenant_id: str = "default"
    user_id: str = "local"
    run_id: str
    agent_id: str | None = None
    parent_id: str | None = None  # event_id of the causing event (delegation, tool call, ...)
    seq: int
    ts: datetime = Field(default_factory=_now)
    type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
