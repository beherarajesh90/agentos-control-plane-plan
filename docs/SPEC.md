# Specification

## 1. Goals

1. Run AI agents durably and observably: every step is an event, runs survive restarts.
2. Be vendor-neutral: any model provider, any tool through MCP.
3. Be governable: least-privilege tool access, approval gates, budgets, audit trail.
4. Be demonstrable: a live dashboard anyone can watch, with a safe public demo mode.

Non-goals for v1: full computer-use agents, a hosted multi-user SaaS, replacing chat products.

## 2. Functional requirements

| ID | Requirement | Status |
|---|---|---|
| FR-1 | Start a run from a goal and an agent definition; stream its events live | Done |
| FR-2 | Resume an interrupted run from the event log alone | Done |
| FR-3 | Enforce step, token and cost budgets; stop on repeated identical tool calls | Done |
| FR-4 | Connect MCP servers (stdio and HTTP) and expose their tools by allowlist | Done (HTTP auth headers pending) |
| FR-5 | Store secrets encrypted and reference them from server configs | Done |
| FR-6 | Separate public demo runs from private runs; protect private data | Done |
| FR-7 | Flag and wrap untrusted tool output | Done |
| FR-8 | Expose the platform as an MCP server | Done |
| FR-9 | Support Claude and OpenAI-compatible providers | Done (Claude not yet live-verified) |
| FR-10 | Approval gates: pause a run on a risky tool call and resume after approve, reject or edit | Done (API and inbox UI) |
| FR-11 | Multi-agent runs: planner, task graph, delegation, shared budgets | Phase 4 |
| FR-12 | Audit view of who did what and why | Done (API and UI; tamper-evident hash chain deferred to phase 9) |
| FR-13 | Knowledge base (RAG) and agent memory | Phase 5 |
| FR-14 | Agent packs: scout, writer with critic, developer, chief of staff, browser monitor | Phase 6 |
| FR-15 | Plain-English agent builder with dry run and versioning | Phase 7 |
| FR-16 | Eval harness with CI gates | Phase 8 |
| FR-17 | Public deployment with demo safety | Phase 9 (deferred) |

## 3. Non-functional requirements

- **Durability.** No state lives only in memory; killing the process mid-run loses no committed event.
- **Security.** Default deny: admin features are off without a token; tenants cannot read each other's runs; secrets never leave the vault through any API.
- **Cost safety.** No run can exceed its configured caps; unpriced models are refused on the private tenant.
- **Portability.** The same code runs on SQLite and Postgres; the test suite runs on both.
- **Observability.** Cost, tokens and latency are derivable from events; heartbeat on streams.

## 4. API reference

Base URL in development: `http://localhost:8000`. Admin routes need `Authorization: Bearer <ADMIN_TOKEN>`.

### Public

| Method and path | Purpose |
|---|---|
| `GET /health` | Liveness |
| `POST /runs` `{goal}` | Start a demo run (scripted agent). Returns `{run_id}` with 202. Rate limited |
| `GET /runs` | List demo runs |
| `GET /runs/{id}/events?after_seq=` | Events of a demo run |
| `GET /runs/{id}/stream?after_seq=` | SSE stream; honors `Last-Event-ID`; 15 s heartbeat |

### Admin

| Method and path | Purpose |
|---|---|
| `PUT /admin/secrets/{NAME}` `{value}` | Store or replace a secret (204) |
| `GET /admin/secrets` | List secret names only |
| `DELETE /admin/secrets/{NAME}` | Delete a secret |
| `POST /admin/mcp/servers` | Connect and persist an MCP server (`name`, `transport` stdio or http, `command`, `args`, `url`, `env` with `${secret:NAME}` refs). Returns the tool names |
| `GET /admin/mcp/servers` | Connected servers and their tools |
| `DELETE /admin/mcp/servers/{name}` | Disconnect and forget |
| `POST /admin/runs` `{goal, agent}` | Start a private run (see agent spec below) |
| `GET /admin/runs` | List private runs |
| `GET /admin/runs/{id}/events` | Events of a private run |
| `GET /admin/runs/{id}/stream` | SSE stream of a private run |
| `GET /admin/approvals?status=pending` | The inbox: pending approval requests with tool, arguments, policy, injection flags and expiry; excludes runs that already ended |
| `POST /admin/runs/{id}/cancel` `{reason?}` | Cancel a run and every unfinished child (202; 404 unknown or foreign; 409 already ended) |
| `GET /admin/audit?run_id=&types=&after_id=&limit=&include_content=&format=json or jsonl` | Tenant-scoped audit query, cursor paged; tool output summarized (size, sha256, flags) unless `include_content=true`; `run_id` selects the run and its children |
| `POST /admin/approvals/{approval_id}/decision` `{decision: approve or reject, arguments?, reason?}` | Decide a pending approval. 200 (also for an identical repeat), 404 unknown or foreign, 409 conflicting decision, run ended or tool unavailable for edits, 410 expired, 422 edited arguments fail the tool's schema |

### Platform MCP server

Mounted at `/mcp` (streamable HTTP, admin token). Tools: `start_run(goal)`, `list_runs()`, `get_run(run_id)`.

### Agent spec (`POST /admin/runs`)

| Field | Rule |
|---|---|
| `name` | 1 to 32 characters: letters, digits, hyphen |
| `instructions` | up to 4000 characters |
| `model` | must exist in the pricing table (`claude-*` uses Anthropic; anything else uses OpenRouter) |
| `tools` | 1 to 32 exact names or globs; bare `*` rejected; must match at least one connected tool |
| `max_steps` | 1 to 30 (default 10) |
| `max_total_tokens` | 1,000 to 200,000 (default 100,000) |
| `max_cost_usd` | above 0, up to 1.0 (default 0.25) |
| `max_tokens` | 64 to 16,000 (default 4,096); includes thinking tokens on Claude |
| `policy` | `{rules: [{match, action allow/require/deny, ttl_s?}], trust_read_only_hints (default true), approval_ttl_s (default 86400)}`; default is fail-closed |
| `effort` | optional `low`, `medium`, `high` (Claude only) |

Error semantics: 401 bad token, 403 admin disabled, 404 unknown or foreign run, 422 invalid spec, 429 rate or concurrency limit, 502 MCP server could not connect, 503 provider key missing.

## 5. Event catalogue

| Type | Emitted when | Key payload |
|---|---|---|
| `RunStarted` | Run begins | `goal`, `agent` (full config) |
| `StepStarted` | Before each model call | `step` |
| `LLMCalled` | After each model call | `response` (text, tool calls, usage, provider blocks), `cost_usd`, `request` summary and hashes |
| `ToolCalled` | A tool call is announced | `call` (id, name, arguments) |
| `ToolResult` | A tool returns | `tool_call_id`, `name`, `content`, `is_error`, `flags` |
| `BudgetExceeded` | A cap is hit | `reason` |
| `LoopDetected` | Repeated identical call | `reason` |
| `RunCompleted` | Final answer | `text` |
| `RunFailed` | Any terminal failure | `reason` |
| `ApprovalRequested` | A gated call is parked | `tool_call_id`, `turn_id`, `call`, `policy{action, rule, source}`, `expires_at`, `context.recent_flags` |
| `ApprovalGranted` | A reviewer approves | `approval_id`, `decided_by`, `original_arguments`, `arguments` |
| `ApprovalRejected` | A reviewer or the expiry sweeper rejects | `approval_id`, `decided_by` (admin or system), `reason` |
| `RunCancelled` | A user cancels (terminal; no event can follow) | `by`, `reason`, `total_cost_usd`, `total_tokens` |
| `MessageSent`, `TaskAssigned`, `PlanCreated`, `TaskCompleted` | Reserved for delegation and planning (S6 to S8) | |

## 6. Configuration

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | SQLAlchemy async URL | `sqlite+aiosqlite:///agentos.db` |
| `ADMIN_TOKEN` | Enables and protects admin routes and `/mcp` | unset (admin disabled) |
| `VAULT_KEY` | Fernet key for secrets | generated into `.vault.key` |
| `ANTHROPIC_API_KEY` | Claude provider | unset |
| `OPENROUTER_API_KEY` | OpenRouter provider | unset |
| `CORS_ORIGINS` | Allowed browser origins (comma separated) | `http://localhost:3000` |
| `MAX_CONCURRENT_RUNS` | Global concurrent run cap | 5 |
| `RATE_LIMIT_PER_MIN` | Run starts per client per minute | 10 |
| `MCP_ALLOWED_HOSTS` | Extra Host headers allowed on `/mcp` | localhost only |
| `NEXT_PUBLIC_API_URL` | Dashboard's API base URL | `http://localhost:8000` |
| `TEST_DATABASE_URL` | Run the test suite on Postgres | unset (SQLite) |

## 7. Roadmap

| Phase | Scope | State |
|---|---|---|
| 1 | Event store, provider layer, runner, tests | Done |
| 2 | API, SSE, dashboard v1 (cloud deploy deferred) | Done |
| 3 | MCP client and server, vault, tenancy, injection defense, Connections page, live verification | Done |
| 4 | Approvals, multi-agent orchestration, budgets roll-up, audit view | In progress: S0 to S5 done (approvals, cancel, audit, inbox UI); S6 delegation onward next. Design in PHASE4-DESIGN.md |
| 5 | RAG (hybrid search, reranking, GraphRAG), memory | Planned |
| 6 | Agent packs and browser agent | Planned |
| 7 | Plain-English agent builder | Planned |
| 8 | Eval harness, CI gates, fault injection | Planned |
| 9 | Hardening, public demo mode, observability, runbook, deploy | Planned |
| 10 | Code Mode, decision model, A2A, context engineering, fine-tuning | Planned |

## 8. Open items

See the end of [PROGRESS.md](PROGRESS.md): MCP connection health, portable `npx` resolution, pinned MCP package versions, a pinned free OpenRouter model for reproducible evals, a warning when free models receive tools that touch real data, and live verification of the Anthropic path.
