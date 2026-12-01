# Architecture

## 1. Overview

AgentOS is a control plane: it runs agents, mediates their access to tools and models, and records everything they do. The central design decision is **event sourcing**: every action is an immutable event appended to a log, and every other view (dashboard, audit, cost, resume, replay) is derived from that log.

```mermaid
flowchart LR
  subgraph Clients
    UI[Next.js dashboard]
    MCPC[Other MCP clients<br/>Claude Desktop, Claude Code]
  end
  subgraph API[FastAPI service]
    PUB[Public routes<br/>/runs, /health]
    ADM[Admin routes<br/>/admin/*]
    PMCP[Platform MCP server<br/>/mcp]
  end
  subgraph Core
    RUN[AgentRunner<br/>agent loop]
    GOV[Governance<br/>injection wrap, allowlists, budgets]
    REG[ToolRegistry]
    MGR[McpManager]
    LLM[Provider interface]
  end
  ES[(Event store<br/>SQLite or Postgres)]
  VAULT[(Encrypted secrets<br/>+ MCP server configs)]
  EXT[MCP servers<br/>filesystem, GitHub, ...]
  P1[Anthropic API]
  P2[OpenRouter / OpenAI-compatible]

  UI -- REST + SSE --> PUB
  UI -- admin token --> ADM
  MCPC -- admin token --> PMCP
  PUB --> RUN
  ADM --> RUN
  ADM --> MGR
  PMCP --> RUN
  RUN --> GOV --> REG
  MGR --> REG
  MGR -- stdio / HTTP --> EXT
  RUN --> LLM --> P1
  LLM --> P2
  RUN -- append --> ES
  ES -- subscribe --> PUB
  ADM --> VAULT
```

## 2. Components

| Component | Location | Responsibility |
|---|---|---|
| Event schema and store | `events/` | Immutable `Event` model; append-only table with per-run gapless `seq`; in-process pub/sub; queries for run lists and unfinished runs |
| Provider layer | `llm/` | Provider-neutral request and response types; `AnthropicProvider`, `OpenAICompatProvider`, `ScriptedProvider` (tests and replay); pricing table |
| Agent runner | `runtime/runner.py` | The agent loop; pure state reconstruction (`rebuild`); budgets; loop detection; stop-reason handling |
| Tool registry | `runtime/tools.py` | Named tools; allowlist resolution with globs (`fs__read_*`) |
| MCP manager | `mcp/manager.py` | Connects MCP servers through the official SDK, registers their tools as `server__tool`, one owner task per connection |
| Vault and configs | `mcp/vault.py` | Fernet-encrypted secrets; persisted MCP server definitions; `${secret:NAME}` resolution at connect time |
| Platform MCP server | `mcp/server.py` | Exposes `start_run`, `list_runs`, `get_run` to other MCP clients |
| Governance | `governance/` | Prompt-injection scanning and wrapping; approval policy (`classify`), decision guards, pending-approval queries |
| Run supervisor | `orchestrator/supervisor.py` | One task per run, no lost wake-ups, resume after restart, clean shutdown |
| API | `api/app.py` | Public, admin and MCP endpoints; admission control; tenancy checks; SSE; approval decisions, cancel, audit, inbox |
| Dashboard | `frontend/` | Run list, agent graph, timeline, Connections page |

## 3. The event model

Every event carries: `event_id`, `tenant_id`, `user_id`, `run_id`, `agent_id`, `parent_id` (the causing event), `seq` (gapless per run), `ts`, `type`, `payload`.

Event types: `RunStarted`, `StepStarted`, `LLMCalled`, `ToolCalled`, `ToolResult`, `MessageSent`, `TaskAssigned`, `ApprovalRequested`, `ApprovalGranted`, `ApprovalRejected`, `BudgetExceeded`, `LoopDetected`, `RunCompleted`, `RunFailed`. Also defined: `RunCancelled` (terminal), `PlanCreated`, `TaskCompleted`. `ApprovalRequested`, `ApprovalGranted` and `ApprovalRejected` are emitted today; `MessageSent`, `TaskAssigned`, `PlanCreated`, `TaskCompleted` and `RunCancelled` arrive with later phase 4 slices. Terminal events carry `total_cost_usd` and `total_tokens`.

Key payload rules:

- `RunStarted`: goal and the full agent config (so a run can be resumed with no other input).
- `LLMCalled`: the full model response (including opaque provider blocks such as Claude thinking blocks), cost, and a request summary with `system_hash`, `tools_hash`, and the tool schemas only when they change. Request messages are not stored; they are derivable from earlier events.
- `ToolResult`: raw content, `is_error`, and injection `flags`. The model sees a wrapped version; the log keeps the raw text for audit.

Causality: `LLMCalled` is the parent of its `ToolCalled` events; each `ToolResult` is a child of its `ToolCalled`.

### Replay versus fork

Because LLM responses and tool results are recorded, a run can be re-fed deterministically (replay) or continued from step N with live calls (fork). Resume after a crash is a special case: `rebuild(events)` folds the log into `RunState`, finds tool calls that have no result yet, executes them, and continues.

## 4. Run lifecycle

```mermaid
sequenceDiagram
  participant C as Client
  participant A as API
  participant R as AgentRunner
  participant L as LLM provider
  participant T as Tool (MCP)
  participant E as Event store
  C->>A: POST /admin/runs (goal, agent spec)
  A->>A: validate spec, admission control
  A->>R: launch task
  R->>E: RunStarted
  loop until done or failed
    R->>E: StepStarted
    R->>L: complete(messages, tools)
    L-->>R: text, tool calls, usage
    R->>E: LLMCalled
    alt stop_reason refusal or max_tokens
      R->>E: RunFailed
    else tool calls
      R->>E: ToolCalled
      R->>T: call (allowlist checked)
      T-->>R: output
      R->>E: ToolResult (flags, raw content)
    else final answer
      R->>E: RunCompleted
    end
  end
  E-->>C: SSE stream of every event
```

Failure paths that end a run with `RunFailed`: step, token or cost budget exceeded; identical tool call repeated `loop_threshold` times; provider error; model refusal; output truncated at `max_tokens`; a model with no pricing entry on a private run.

## 4a. Approval gates (parking)

Admin runs carry a `policy`. For each tool call the runner classifies it: an explicit `deny` rule wins, then `require`, then `allow`; with no matching rule a tool annotated read-only by its MCP server runs freely and anything else needs approval (fail closed). Explicit rules always beat server hints.

A gated call emits `ApprovalRequested` (its event id is the approval id) and the run **parks**: the runner returns, the supervisor drops the task, and nothing is held in memory. A decision is an event (`ApprovalGranted` or `ApprovalRejected`) appended with a precondition ("no decision yet", and a grant must not be late) inside the store's per-run lock, so concurrent decisions record exactly one event. Recording a decision wakes the run; `rebuild()` folds the log and continues. Granted calls write `ToolCalled{approval_id}` immediately before executing, which gives at-most-once execution for gated tools: if the process dies mid-call, the next pass reports an "outcome unknown" error instead of running the tool again. Rejections, denials and unknown outcomes are shown to the model as plain platform text, not wrapped as untrusted tool output. Approvals expire (default 24 hours): a sweeper appends a system rejection and wakes the run. A repeated rejected or denied call counts toward loop detection. At most 10 approvals can wait per assistant turn.

**Cancel.** `RunSupervisor.cancel` appends `RunCancelled` first (after it, the store refuses every append, so an in-flight step cannot write), then cancels the task, and cascades to unfinished descendants (child ids are `<parent>.<suffix>`). A shutdown, by contrast, appends nothing, so interrupted runs resume on the next start.

**Audit and inbox are queries over the log**, not projections: `GET /admin/audit` pages by the global row id; the inbox lists `ApprovalRequested` events with no decision whose run has not ended.

## 5. Tenancy and access

| Tenant | Who | Provider and tools | Visibility |
|---|---|---|---|
| `demo` | Anyone | Scripted provider and built-in demo tools only | Public routes (`/runs...`) |
| `private` | Holder of `ADMIN_TOKEN` | Real models and the admin MCP tool registry | Admin routes (`/admin/runs...`) only |

Every event is stamped with its tenant, including `RunStarted`. Requests for another tenant's run return 404, not 403, so run ids cannot be probed. The demo path cannot reach admin-connected tools because its runner is constructed with a separate registry.

## 6. Security model

1. **Admin gate.** Admin routes and the `/mcp` mount require `Authorization: Bearer <ADMIN_TOKEN>` (constant-time comparison). With no token configured they return 403.
2. **Allowlists, least privilege.** An agent only sees and may only call tools matching its allowlist. Bare `*` is rejected for admin runs; the allowlist must match at least one connected tool.
3. **Untrusted tool output.** Output is size-capped (20,000 characters), scanned for injection phrasing, flagged on the event, and wrapped in `<untrusted_tool_output>` markers before the model sees it. This is defense in depth, not a guarantee; real protection is the allowlist plus approval gates (phase 4).
4. **Secrets.** Encrypted with Fernet (key from `VAULT_KEY` or a gitignored `.vault.key`); write-only through the API; referenced from configs as `${secret:NAME}` and resolved only at connect time; unknown references fail closed.
5. **Subprocess isolation.** The MCP SDK passes stdio servers only a small safe environment (PATH, HOME or Windows equivalents). A test asserts a connected server cannot read `ADMIN_TOKEN`, `VAULT_KEY` or provider keys.
6. **Budgets fail closed.** A model without a price entry cannot run on the private tenant, so a cost cap can never silently do nothing. Cost is keyed on the requested model.
7. **Admission control.** Per-client rate limit, global concurrent-run cap, goal length cap, and server-side caps on every field of an agent spec.
8. **DNS-rebinding protection** on the platform MCP server; public hostnames go in `MCP_ALLOWED_HOSTS`.

## 7. MCP integration

- **Client side.** `McpManager.add_server(name, target)` accepts a URL (streamable HTTP), `StdioServerParameters`, or an in-process server (tests). Each connection lives in its own long-running task because the SDK uses anyio cancel scopes that must be entered and exited in one task. Tools are registered as `name__tool`; names are validated against the provider tool-name format.
- **Server side.** `/mcp` exposes `start_run`, `list_runs`, `get_run`. A dedicated owner task runs the session manager for the same anyio reason.

## 8. Streaming

`GET /runs/{id}/stream` (and the admin variant) replay events after `after_seq` (or `Last-Event-ID`), then stream new ones, with a 15 second heartbeat comment so proxies keep the connection open. Public streams use the browser `EventSource`. `EventSource` cannot send an `Authorization` header, so private streams use an authenticated `fetch` reader that reconnects with `?after_seq=`.

## 9. Persistence

SQLite for development and tests, Postgres (with the pgvector image) for production. Tables: `events`, `secrets`, `mcp_servers`. A unique constraint on `(run_id, seq)` is the backstop for ordering; a per-run lock gives gapless sequence numbers within one process. The same test suite runs on both databases.

## 10. Known limits and planned changes

- Runs execute inside the API process. When workers split out, event fan-out will use Postgres `LISTEN/NOTIFY`; until leases exist, run only one instance (startup resumes unfinished runs).
- Connection health for MCP servers is not tracked yet (a dead server keeps its tools registered).
- Anthropic path is implemented to the current API but not yet verified against the live service.
- Approval gates are implemented (slices S0 to S2). Multi-agent task graphs, budget roll-up, cancellation and the audit view follow; see [PHASE4-DESIGN.md](PHASE4-DESIGN.md) and [SPEC.md](SPEC.md).
