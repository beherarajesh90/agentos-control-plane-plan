"""Approval policy: which tool calls run freely, which need a human, which are denied.

Precedence (most restrictive wins): any matching `deny` rule, then any `require` rule, then any
`allow` rule. With no matching rule the default is fail-closed: a tool annotated read-only by its
MCP server runs freely (when the policy trusts hints); everything else needs approval.
Explicit rules always beat hints, so an admin rule cannot be overridden by a server's annotations.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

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
