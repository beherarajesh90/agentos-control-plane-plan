# Phase 4 design: orchestration, approvals, budgets, audit

Status: proposed (produced by the architect agent, reviewed against the code and by the advisor); implementing in the slices in section 7. The defaults in section 9 stand unless you change them.

## 0. Decisions in brief

- **Multi-agent shape:** parent and child runs, not several agents inside one run. `RunState` and `rebuild()` assume one agent per run, so this keeps `AgentRunner` intact. Depth is 1 in phase 4: a root agent may delegate, a root plan run may schedule tasks, children never delegate.
- **Pausing ("parking"):** a run is parked when the fold of its log says it is blocked. The runner returns and the supervisor drops its task. Nothing about the pause lives in memory. Restart, approval, a finished child and expiry all wake a run the same way: `ensure_running(run_id)` then `run()` then `rebuild()`.
- **External writers:** only three things are appended to a run's log by something other than its own runner: approval decisions, `RunCancelled`, and system expiry. Each goes through a store-level precondition guard. A child never writes into its parent's log; it wakes the parent, which reads the child's terminal event and records the result itself.
- **No new columns on `events`.** The approval inbox, run tree and audit log are queries over the log, so no projection table can drift. The tree comes from the run id: child id is `"{parent_run_id}.{h8}"`.

## 1. Changes required first

1. **`EventStore.append`** (inside the existing per-run lock and session): terminal guard (raise `RunClosed` if the last event is terminal); optional `precondition` callback over the run's events raising `Conflict`; map `IntegrityError` on `uq_events_run_seq` to `Conflict`; add `last_event(run_id)`; add `query(tenant, types, run_prefix, after_id, limit)` with the global row id as cursor; `list_runs(roots_only)`; SQLite `journal_mode=WAL` and `busy_timeout=5000`.
2. **`events/schema.py`:** add `RunCancelled` (terminal), `PlanCreated`, `TaskCompleted` (names within 32 characters). Terminal payloads gain `total_cost_usd` and `total_tokens`. Fix `get_run` in the platform MCP server so a cancelled run is not reported as completed. Update the frontend event union and `isTerminal`.
3. **`orchestrator/supervisor.py` (`RunSupervisor`)** extracted from the `create_app` closures: `ensure_running`, `spawn_child`, `cancel`, `sweep`, `expire_approvals`, `active`. Injectable `provider_factory` and `clock`. One task per run plus a `rerun` set so wakeups are never lost (check the set and pop the task with no `await` between). Shutdown cancels tasks without appending `RunCancelled`, so they resume on restart. Admission control counts root runs only.
4. **`runtime/runner.py`:** `_execute_pending` returns `done | failed | parked`. `rebuild()` gains per-turn state (`turn_id`, approvals, executed, children keyed by `(turn_id, call_id)`) and cumulative state (signatures, reserved and spent cost, lineage, team, limits, kind) and a derived status. **Bug to fix first:** `called_ids` is run-wide and keyed by `call.id`, but ids repeat across turns (the demo provider hardcodes one; free OpenRouter models may duplicate or omit ids). Key everything by `(turn_id, call_id)`. Synthesize ids for missing or duplicated ones **only inside `OpenAICompatProvider` at parse time**, so the synthesized ids are stored in the `LLMCalled` response and rebuild sees the same ones. Never rewrite Anthropic tool-call ids: `provider_blocks` replay the original `tool_use` ids and a mismatched `tool_result` id is a 400. Keep the `rebuild == live` property test and extend it to every scenario.
5. **`Tool.meta`** (`read_only`, `destructive`) filled by the MCP manager from tool annotations (read defensively; `annotations` may be `None`).
6. **No forced `tool_choice`.** Forced `any`/`tool` returns a 400 on `claude-opus-5-5` and `claude-sonnet-5-5`, and free OpenRouter models may ignore it. The planner offers a `submit_plan` tool with `auto` choice, instructs the model to call it, and treats a text reply as a repair-loop failure. On Claude, `strict: true` or `output_config.format` is a later refinement.
7. **`AgentConfig` and `AgentSpec`:** `approvals: list[ApprovalRule]`; `AdminRun` gains `mode` (agent or plan), `team` (at most 4 members), limits and policy fields. A `RunStarted` without a `policy` key means no gating, so old unfinished runs do not park on resume.
8. **Tests:** a stateless `RuleProvider` in `tests/fakes.py` (response is a function of agent and last message). The pop-based `ScriptedProvider` breaks across restarts and with parallel children.

## 2. Approval gates

Classification (`governance/approvals.py`), in order:

1. The allowlist, as today. Calls not on it get an error result and never go to approval.
2. Agent rules frozen in `RunStarted`: `{match: glob, action: allow|require|deny, ttl_s?}`. Any `deny` wins, then any `require`, then `allow`, so concatenating rule lists is the most restrictive union.
3. Default, fail-closed on the private tenant: allow if the tool is annotated `read_only` and `trust_read_only_hints` is true; otherwise require. Annotations never override an explicit rule.
4. A future `DecisionModel` hook may only escalate allow to require, never relax.
5. `delegate` is read-only by default (escrow covers cost); admins can gate it with a rule.

Event sequence for a gated call: `LLMCalled`, `ApprovalRequested`, park, `ApprovalGranted` or `ApprovalRejected`, then (if granted) `ToolCalled{approval_id}` immediately before execution, then `ToolResult`. `ToolCalled` means "execution started", giving **at-most-once** execution for gated tools. On resume, a `ToolCalled` carrying an `approval_id` and no result produces an error result ("outcome unknown: process restarted during execution; verify before retrying"); an ungated `ToolCalled` without a result is re-invoked (at-least-once). Policy is never re-evaluated on resume.

Turn processing: first pass emits `ApprovalRequested` for every gated call lacking one (so a restart while parked writes nothing); second pass runs calls in model order: allowed run, granted run with possibly edited arguments, rejected or expired produce an error result and continue, pending stops the pass. If any call lacks a result, park.

Loop detection counts signatures when `ToolCalled` and `ApprovalRejected` are folded, never at `ApprovalRequested`. At most 10 pending approvals per run tree.

Payloads: `ApprovalRequested{tool_call_id, turn_id, call, policy{action, rule, source}, expires_at, context{recent_flags, root_run_id}}` (the approval id is this event's `event_id`); `ApprovalGranted{approval_id, decided_by, original_arguments, arguments, note?}`; `ApprovalRejected{approval_id, decided_by, reason}`; `ToolResult` gains optional `approval_id`, `reviewer_note`, `rejected`. Edited arguments are announced to the model in a note outside the untrusted wrapper because the assistant's `tool_use` block cannot be rewritten.

Decision API: `POST /admin/approvals/{approval_id}/decision` with `{decision, arguments?, reason?}`. Edits may change only arguments and are validated against the tool's `input_schema`. Race outcomes: same decision twice returns 200; conflicting decision 409; approve after cancel 409; expired 410; concurrent approves yield exactly one event.

Expiry: absolute `expires_at` (rule `ttl_s`, else run default 24 hours). A lifespan sweeper (startup and every 30 seconds, injectable clock) appends a guarded system rejection and wakes the run. `rebuild` never reads the clock.

## 3. Multi-agent model

- **Roster, not LLM-written configs.** `POST /admin/runs` takes `team`. A root with a non-empty team gets a `delegate` control tool `{agent: enum(roster), task, budget_usd?}` handled by the runner. The model chooses only which admin-defined agent runs and its task text, so it cannot escalate privileges or cost.
- **Spawning order** (same on resume): parent emits `TaskAssigned` (deterministic child id from turn and call id) and `MessageSent`; the supervisor appends the child's `RunStarted` with an "empty log" precondition, so a duplicate spawn is a no-op.
- **Result return, single writer:** the child's terminal event wakes the parent; the parent reads the child's last event and writes the `ToolResult` itself, passing child output through the injection scan and wrap. This also reconciles a crash between the child's terminal event and the parent's result.
- **No escalation:** admission requires each member's resolved tools to be a subset of the root's; at spawn, a child's tools are frozen to concrete names intersected with the parent's; child approval rules are parent rules plus member rules; the child inherits the parent's tenant.
- **Budget roll-up (escrow, cost only):** available = cap minus own spend minus open reservations minus children spent. A delegate call reserves `min(requested, available)`; below 0.01 USD it errors. The child runs with that cap; the actual cost replaces the reservation when folded. Steps and tokens stay per run. Each run can overshoot by one LLM call.
- **Limits:** depth 1, 4 children per root, 3 parallel per turn, repeated identical delegations hit loop detection. Parent waits on child and child waits on a human or expiry, so there is no deadlock.
- **Cancellation:** `POST /admin/runs/{id}/cancel` appends `RunCancelled` (guarded), cancels the active task, cascades to non-terminal children by id prefix; a sweep reaps orphans.

## 4. Planner

`mode: "plan"` runs a `PlanRunner`. A `submit_plan` tool call (auto choice, with instructions to call it) returns `{tasks: [{id, agent, goal, depends_on}]}` (at most 8). Validation: unique ids, dependencies exist, agents in the roster, topological sort for cycles. Invalid plans get a repair loop (two retries) then `RunFailed`. Events: `PlanCreated`, `TaskAssigned{source: plan}`, `TaskCompleted`. A deterministic scheduler launches ready tasks up to the parallelism cap; each child's goal is its task text plus dependency outputs wrapped as untrusted. On task failure with nothing running and replans left (2), the planner revises the plan while keeping completed tasks. When all tasks complete, one tool-less LLM call synthesizes the result.

## 5. Audit log

`GET /admin/audit?root_run_id=|run_id=&types=&after_id=&limit<=500&format=json|jsonl`: a tenant-scoped query over events with the global row id as cursor. Default types: tool calls and results, approval events, task and message events, budget and loop events, terminal events. `ToolResult.content` is replaced by `{size, sha256, flags}` unless `include_content=1`. A tamper-evident hash chain is deferred to phase 9.

## 6. API and dashboard additions

Endpoints (admin, private tenant): extended `POST /admin/runs` (mode, team, approvals, limits); `GET /admin/runs` (roots only); `POST /admin/runs/{id}/cancel`; `GET /admin/runs/{id}/tree`; `GET /admin/approvals?status=pending`; `POST /admin/approvals/{id}/decision`; `GET /admin/audit`; later a merged tree stream.

Dashboard: an approvals inbox (polling, toast on new request, JSON arguments with an edit-and-approve box, policy reason, injection flags, expiry countdown); run view with tree, status badges and cancel; a task board (kanban plus DAG for plans); an audit tab with JSONL export.

## 7. Build order (vertical slices, each with its proving tests)

| Slice | Scope | Key proofs |
|---|---|---|
| S0 | Prerequisites (section 1) | Append after terminal raises; concurrent guarded appends yield one event; `IntegrityError` maps to `Conflict`; supervisor wake-while-running relaunches; shutdown appends nothing; reused call ids work; all existing tests pass |
| S1 | Single-agent gate (runtime) | Gated call requests approval and releases the task; grant runs once; reject continues; edit validated; mixed turns keep order; at-most-once after crash; repeated rejection trips loop detection; read-only hint allows; explicit rule beats hint; legacy logs not gated; `rebuild == live` |
| S2 | Approval API, expiry, restart | Idempotent and conflicting decisions; concurrent decisions; approve after cancel; injected-clock expiry; restart while parked then approve completes with the tool run exactly once; demo tenant cannot see the inbox |
| S3 | Cancel and cascade | Cancel while running or parked; terminal returns 409 |
| S4 | Audit | Filters, cursor paging, content omitted by default, tenant isolation |
| S5 | UI | Inbox, audit tab, cancel, verified in the browser |
| S6 | Delegation | Parallel children; subset rule; frozen tools; inherited rules; escrow caps; crash recovery with exactly one child; cancel cascade; wrapped child output |
| S7 | Exit criterion | Root delegates, child hits a gate, app restarts, approve; child runs the tool exactly once, no duplicate child, parent completes (SQLite and Postgres) |
| S8 | Planner | `submit_plan` via auto tool choice on both providers; text reply triggers repair; dependency order with parallelism; repair; replan; restart mid-plan |
| S9 | Task board and tree | `/tree` shape; merged stream |
| S10 | Optional | Scripted demo team; peer `send_message` |

## 8. Top risks

1. Two runners on one run cause duplicate side effects: prevented in-process by the supervisor invariant; unsafe across processes until leases exist.
2. Re-execution after a crash: gated tools at most once, ungated at least once; pass `tool_call_id` as an idempotency key where tools accept one.
3. Policy bypass through lying MCP hints, delegation or edited arguments: explicit rules beat hints, rule union, frozen allowlists, schema validation, tenant checks.
4. Injected content driving delegation spend: roster only, escrow, fanout and parallelism caps, loop detection.
5. SQLite write contention with parallel children: WAL and busy timeout; run the suite on Postgres too.
6. Free OpenRouter models skipping `submit_plan` or mangling call ids: repair loop, id synthesis in the OpenAI-compatible provider, pin a model for the planner.
7. `rebuild` and the live runner drifting: keep the property test per scenario.
8. Budget overshoot of one call per run.

## 9. Defaults pending confirmation

Approval TTL 24 hours (expiry rejects, it does not fail the run); no approvals for the public demo in phase 4; depth greater than 1 later; only cost rolls up the tree; real reviewer identity in phase 9.
