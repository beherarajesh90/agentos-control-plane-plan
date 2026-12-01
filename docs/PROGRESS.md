# AgentOS progress log

Project docs: [README](../README.md), [ARCHITECTURE](ARCHITECTURE.md), [TECH-STACK](TECH-STACK.md), [SPEC](SPEC.md). Keep them in sync with this log when design changes.

Source of truth for build state. Update after every meaningful step. Full plan: `C:\Users\Beher\.claude\plans\lets-plan-the-project-inherited-falcon-of-ec331c91-3c28-4817-9c23-1f7769eeb0f5.md`

## Goal
Open, self-hosted, vendor-neutral control plane for AI agent teams: live dashboard, MCP integrations, governance, replay, evals. Deployed live on cloud. Portfolio project for AI engineering roles.

## Decisions
- Python 3.12 backend (FastAPI, SQLAlchemy async, Pydantic v2). SQLite in dev, Postgres+pgvector in prod.
- Runtime and orchestration from scratch; official MCP Python SDK for protocol.
- Event sourcing: state rebuilt from event log only (resume, replay, fork).
- Dashboard: Next.js + TypeScript, React Flow (agent graph), **three.js (3D/visual hero and graph effects), 21st.dev components (UI)**, SSE live events.
- Deploy: Vercel (dashboard), Fly.io or similar (API/workers), Neon/Upstash. Demo mode with spend caps.
- Later modules: Code Mode (tool_mode: code), Jev DecisionModel layer, A2A, skills/context engineering, GraphRAG, fine-tuning.
- LLM pricing is config-driven (unknown model = cost 0). Fill real prices before relying on cost budgets.

## Environment notes
- Docker Desktop 29.9.2 installed and working (not on Git Bash PATH; use PowerShell or add to PATH). WSL2 Ubuntu 24.04 present.
- Next.js 16.4.6 and @xyflow/react 13.0.3: APIs differ from older docs. Read `frontend/node_modules/next/dist/docs/` before Next code. xyflow v13 has no `colorMode` prop; dark styling comes from `.dark` on html.
- Windows 11, Python 3.12.7, uv 0.12.3, Node 26.13.1, pnpm 10.33.2, git 2.45.
- **Docker not installed.** Needed from phase 2 (Postgres/Redis local, sandboxes). Dev uses SQLite until then.
- pytest basetemp set to `.pytest_tmp` (system temp dir gave PermissionError).

## Status
| Phase | State |
|---|---|
| 1 Foundation | Done (committed). Anthropic live smoke test pending (needs ANTHROPIC_API_KEY) |
| 2 Visibility (cloud deploy deferred) | Done locally: FastAPI + SSE done (14 tests pass). Dashboard v1 verified in browser against live API (docs/dashboard-v1.png). Advisor blockers done: public-safety limits, SSE heartbeat/resume/404, startup resume sweep, Postgres test run (19 pass on SQLite and Postgres). Remaining: Dockerfile(s), CI/CD, host choice, first cloud deploy, 21st.dev/UI polish |
| 3-10 | Not started |

## Done so far (phase 1)
- `backend/src/agentos/events/{schema,store}.py`: Event model, EventType, append-only store with per-run seq, subscribe (replay then stream).
- `backend/src/agentos/llm/{base,providers}.py`: provider-neutral types, ScriptedProvider, AnthropicProvider, Pricing/cost.
- `backend/src/agentos/runtime/{tools,runner}.py`: ToolRegistry, AgentRunner (budgets, loop detection, tool allowlist, crash-safe resume via `rebuild`).
- `backend/tests/test_runtime.py`: 11 tests (events, causality, permissions, loop, budgets, cost, crash resume, rebuild, subscribe).

- `backend/src/agentos/api/app.py`: POST /runs, GET /runs, GET /runs/{id}/events, GET /runs/{id}/stream (SSE), /health. `demo.py`: zero-cost DemoProvider + add tool. Store gained `list_runs`.

- `frontend/`: Next.js 16 + Tailwind 4 + shadcn/ui; libs: motion, @xyflow/react, three + r3f + drei, recharts, cmdk, sonner, @tanstack/react-query, lenis, lucide-react. Components: dashboard, agent-graph (derived from events), event-timeline (motion), hero-scene (three.js, lazy), `use-run-stream` SSE hook.
- UI libs to explore next: 21st.dev registry (via shadcn CLI), Magic UI, Aceternity UI, React Bits, Vercel AI Elements (verify existence), Tremor/visx for charts.

## Design decisions log
- Postgres in compose uses host port **5433** (a local Postgres already owns 5432). Run tests on it with `TEST_DATABASE_URL=postgresql+asyncpg://agentos:agentos@localhost:5433/agentos`. Docker CLI lives at `C:\Program Files\Docker\Docker
esourcesin` (add to PATH).
- Public API safety (moved from phase 9 to phase 2): `POST /runs` takes only `goal` (max 500 chars); callers cannot supply agent config; demo agent only; per-client rate limit (10/min) and max concurrent runs (5), both env-configurable.
- SSE: 15s heartbeat comment, `Last-Event-ID` resume, 404 for unknown runs; client relies on EventSource auto-reconnect.
- Pub/sub is in-process. v1 keeps runs inside the API process. When API and workers split, use Postgres LISTEN/NOTIFY (no Redis needed for this).
- Restart resume: startup sweep resumes unfinished runs; single instance only until leases exist.
- **Deviation from plan:** `LLMCalled` stores a request summary, not the full request (messages derive from prior events). TODO: store hash of system prompt + tool specs and snapshot each distinct tool-spec set once, since MCP tool schemas will change.
- TODO test: resumed tool call is counted twice by loop detection (signature already in history after rebuild). Add before phase 4.
- `.gitattributes` forces LF (needed for Dockerfiles and shell entrypoints).

## Next
1. Scaffold `frontend/` Next.js dashboard: live run list, event timeline, agent graph (React Flow), 21st.dev components, three.js hero.
2. Dockerfile for API, GitHub Actions CI, deploy to cloud (decide host).
3. Anthropic live smoke test once API key set. Install Docker Desktop (user action) before Postgres/sandbox work.

## Open questions
- Hosting final choice (Fly.io vs AWS) at phase 2 kickoff.
- Jev access/pricing unverified (sources conflict).
- Project name "AgentOS" placeholder; check clashes.

## Hosting decision (pending user account setup)
- Fly.io has no real free tier for new accounts (trial only). Render free sleeps after 15 min. Koyeb/Railway limits conflict across sources.
- Recommended: Oracle Cloud Always Free ARM VM (always on, card needed, verify current size: sources say 4 OCPU/24 GB or halved to 2/12 in mid-2026; idle VMs can be reclaimed) running Docker Compose (API, Postgres+pgvector, Caddy for TLS), provisioned with Terraform, deployed by GitHub Actions over SSH. Dashboard on Vercel Hobby.
- Why not Cloud Run: scale-to-zero and CPU throttling after response break in-process background runs unless always-on CPU is paid for.
- Fallback if Oracle capacity is unavailable: Render or Railway for the API, Neon free Postgres.
- UI pick (user said choose the best): 21st.dev via shadcn CLI for blocks, Magic UI for 1-2 effects, recharts (already installed) for charts. Skip AI Elements until verified. Install when a view needs them.
- Next work that needs no account: Dockerfiles (api, web), prod compose + Caddyfile, Terraform skeleton, GitHub Actions CI.

## Deployment deferred (user decision, 2026-12-01)
Cloud deploy (Oracle VM, Terraform, CI/CD, domain) is postponed until later. Build continues locally with phase 3 (MCP). Plan note "deploy continuously" is suspended; revisit before phase 9. Public-safety limits already in the API so deploy stays safe when resumed.

## Phase 3 (MCP) progress
- `backend/src/agentos/mcp/manager.py`: McpManager using official `mcp` SDK 2.3.0 (`mcp.Client`; v2 renamed FastMCP to `MCPServer`). Tools namespaced `<server>__<tool>`; each connection owned by a dedicated task (anyio cancel scopes cannot cross tasks); output capped at 20k chars; MCP errors become error results.
- Agent allowlists accept globs (`github__*`) via `ToolRegistry.resolve`. 27 tests pass.
- TODO phase 3: API endpoints to add/list/remove servers, credential vault, platform-as-MCP-server, real servers (filesystem, GitHub), Connections page, prompt-injection filter on tool output, then advisor review.
- Remote: https://github.com/beherarajesh90/agentos-control-plane-plan (user-created, was empty).
- Done: admin API (`/admin/*`, Bearer `ADMIN_TOKEN`, disabled when unset) for MCP servers and secrets; Fernet vault (`VAULT_KEY` or `.vault.key`); configs persisted and reconnected on startup; secret refs `${secret:NAME}` resolved at connect time, never returned. Stdio MCP servers run subprocesses: admin-only by design.
- Done: injection defense `governance/injection.py` (wrap tool output as untrusted data, heuristic flags on ToolResult events, raw content kept for audit). Model sees wrapped text. 42 tests pass.
- Fixed: lifespan teardown now awaits cancelled run tasks before closing the engine (full suite hung without it).
- Remaining phase 3: real filesystem server smoke test, Connections page in dashboard, platform-as-MCP-server, HTTP MCP with auth headers (use `create_mcp_http_client(headers=...)` + `streamable_http_client`), advisor review.
- Done: AgentOS as MCP server (`mcp/server.py`: start_run, list_runs, get_run), mounted at `/mcp` behind `ADMIN_TOKEN` (ASGI guard, DNS-rebinding protection on; add public hostnames to `MCP_ALLOWED_HOSTS`). Session manager and MCP connections each live in an owner task (anyio scopes cannot cross tasks). Real filesystem server verified via `npx.cmd -y @modelcontextprotocol/server-filesystem <dir>` (on Windows use `npx.cmd`). 48 tests pass.
- Remaining phase 3: Connections page (UI), HTTP MCP auth headers, advisor review.
- Done: Connections page (`/connections`): admin token gate (sessionStorage), MCP server list/add/remove, secrets (write-only). Verified in browser against live API with the real filesystem MCP server (16 tools). Screenshot `docs/connections-v1.png`. Run API with `ADMIN_TOKEN=devtoken` for local use.
- Phase 3 left: HTTP MCP auth headers; advisor review (requested by user after each task).

## Advisor review after phase 3 plumbing (done)
- Tenancy: `AgentRunner(tenant_id=...)`; public routes serve only tenant `demo`; admin routes (`/admin/runs`, `/admin/runs/{id}/events|stream`) serve only `private`; cross-tenant access returns 404. Bug found by tests: `RunStarted` was written under the default tenant; fixed.
- `POST /admin/runs`: validated `AgentSpec` (caps on steps/tokens/cost, bare `*` rejected, allowlist must match connected tools, model must have pricing), real `AnthropicProvider`, admin MCP registry, strict pricing (unpriced model fails the run). Needs `ANTHROPIC_API_KEY`. Pricing in `llm/pricing.py` (from claude-api skill, 2026-11-03: opus-5-5 $4/$20, sonnet-5-5 $2/$10, haiku-5-5 $0.10/$0.50 per MTok).
- Cost lookup keys on the requested model. MCP tool names validated against `^[a-zA-Z0-9_-]{1,64}$`. SDK stdio env isolation verified by test (subprocess sees none of ADMIN_TOKEN, VAULT_KEY, ANTHROPIC_API_KEY unless set via vault refs).
- Startup resume sweep picks the runner by tenant.
- Still open (advisor should-fix): dead MCP connection detection and UI status, store `npx` and resolve with `shutil.which`, pin MCP package versions in docs, LLMCalled tool-spec snapshot, loop-detection double-count test, dashboard fetch-based SSE for private runs.
- BLOCKED on user: `ANTHROPIC_API_KEY` (with a spend limit) for the live slice (real agent reads `.scratch/note.txt` through the filesystem MCP server on the dashboard). Optional GitHub token for the GitHub MCP server.
- Dashboard: Demo/Private scope toggle (Private needs the admin token from Connections), authenticated fetch-based SSE reader for private runs (reconnects with `after_seq`), "Run file reader" preset (read-only fs tools, haiku, $0.10 cap). Fixed hydration mismatch (token read via `useSyncExternalStore`). Demo flow re-verified in browser; private flow awaits ANTHROPIC_API_KEY.
- Provider-neutral LLM layer now has `OpenAICompatProvider` (OpenRouter default). Models starting `claude-` use Anthropic (`ANTHROPIC_API_KEY`); anything else uses OpenRouter (`OPENROUTER_API_KEY`). `openrouter/free` is priced at 0 (step/token caps still bound runs; free endpoints may log prompts, so use only non-sensitive data). Dashboard Private scope has a model selector. 68 backend tests pass. User cannot reuse the Claude Code (claude.ai subscription) login as an API key.

## Phase 3 exit criterion MET (2026-12-01)
Live slice verified in browser: a real model (`openrouter/free` via OpenRouter) ran as a private agent, called `fs__list_directory` then `fs__read_text_file` on the real filesystem MCP server, and answered "hello from agentos". 12 events, shown live on the dashboard (Private scope): graph + timeline. Screenshot: `docs/live-private-run.png`. API loads keys with `uvicorn ... --env-file ..\.env` (root `.env`, gitignored, has OPENROUTER_API_KEY; `ADMIN_TOKEN` set in the shell). Start: `$env:ADMIN_TOKEN="devtoken"; uv run uvicorn agentos.api.app:app --port 8000 --env-file ..\.env` from `backend/`.
- UI nit: header "Connections" link overlaps the 3D hero canvas; fix layout.

## Anthropic provider fixes (advisor review, 2026-12-01)
- No sampling params sent for Claude (SDK 2.15 has no `temperature`); optional `effort` -> `output_config.effort`; `max_tokens` default 4096, cap 16000 (includes thinking).
- Thinking blocks preserved: `LLMResponse.provider_blocks` / `Message.provider_blocks` stored in `LLMCalled`, replayed unchanged by `to_anthropic_message`, rebuilt from the log after restart. OpenAI-compat ignores them.
- `refusal` -> RunFailed with category; `max_tokens` / `length` -> RunFailed (never a silent success); OpenAI `content_filter` -> refusal.
- `LLMCalled.request` now has `system_hash`, `tools_hash`, and `tool_specs` snapshot only when the hash changes (closes the earlier deviation TODO).
- Loop detection no longer double-counts a resumed tool call (test added).
- 77 backend tests pass. **Anthropic path still unverified live** (no ANTHROPIC_API_KEY). Dropdown labels it. TODO when a key exists: add server-side `fallbacks` for Sonnet/Opus 5.5 per the skill (needs beta endpoint); Haiku 5.5 has none.
- Should-fix still open: pin a specific `:free` OpenRouter model (router hops between models, hurts eval reproducibility); refuse or warn when a free model gets tools on servers holding real data (before phase 6); dead MCP connection status; `npx` via `shutil.which`; pin MCP package versions; header/Connections-link overlap with hero canvas.
- NEXT: phase 4 (orchestration, task graphs, approvals, budgets). Design with the architect agent first.

## Phase 4 design (architect agent, 2026-12-01)
Saved as `docs/PHASE4-DESIGN.md`: parent/child runs, parking via rebuild(), approval gates with at-most-once execution for gated tools, escrow budgets, roster-based delegation (no privilege escalation), planner with replan, audit query, slices S0 to S10. Build order starts with S0 prerequisites (store guards, supervisor extraction, call-id keying by (turn_id, call_id), tool meta). Documentation files (README, ARCHITECTURE, TECH-STACK, SPEC) written earlier; update ARCHITECTURE and SPEC as slices land.

## Phase 4 S0 (prerequisites) DONE
- Store: terminal guard (`RunClosed`), `precondition` callback and `Conflict` (also from unique-constraint races), `last_event`, tenant-scoped `query` with global cursor and run-prefix tree selection, `list_runs(roots_only)`, SQLite WAL + busy_timeout.
- Events: `RunCancelled` (terminal), `PlanCreated`, `TaskCompleted`; terminal payloads carry `total_cost_usd` and `total_tokens`; platform MCP `get_run` reports cancelled; frontend union and `isTerminal` updated.
- `orchestrator/supervisor.py` `RunSupervisor`: one task per run, no lost wake-ups (`rerun`), shutdown appends nothing, `resume_unfinished(tenants)`; app.py now uses it (admission control still in app.py so tests can patch limits).
- Runner: tool-call ids keyed per assistant turn (ids repeat across turns; bug fixed, test added). Synthesized ids only in `OpenAICompatProvider`; Anthropic ids are never rewritten (provider_blocks replay them).
- `Tool.meta` (read_only/destructive) filled from MCP annotations. Real filesystem server annotations verified: read/list/search/info tools `read_only=True`; write/edit/move/copy/create/append `read_only=False` (edit/move/write `destructive=True`).
- No forced `tool_choice` anywhere (design amended: planner uses `submit_plan` with auto choice).
- 89 tests pass on SQLite and on Postgres (port 5433). Browser re-verified after refactor: demo run, private file-reader run, MCP server reconnected after API restart.
- NEXT: S1 single-agent approval gate. Note default-require parks un-annotated tools: the admin-run tests using `echo__*` and the dashboard preset need explicit allow rules once gating lands.

## Phase 4 S1 (single-agent approval gate) DONE
- `governance/approvals.py`: `ApprovalRule`, `Policy`, `classify` (deny > require > allow; default fail-closed; read-only hint allows only when no rule matches).
- Runner: `_execute_pending` returns done/failed/parked. Pass 1 emits `ApprovalRequested` for every gated call (idempotent), pass 2 runs calls in model order and parks at the first pending approval. Grant runs with the (possibly edited) arguments and writes `ToolCalled{approval_id}` immediately before execution: gated tools run at most once (a crash mid-call yields an "outcome unknown" error result on resume). Reject returns an error result and the run continues; repeated re-requests of a rejected call trip loop detection (signature counted at ApprovalRejected). First decision wins. Reviewer edit note rendered outside the untrusted wrapper. `policy=None` (legacy logs, demo) means no gating.
- Admin run specs now carry `policy` (default fail-closed). The `echo__*` admin-run tests use an explicit allow rule; the dashboard file-reader preset needs none because the real filesystem server annotates read tools read-only.
- 104 tests pass (SQLite). Still TODO in S2: approval decision API (idempotency, 409/410), expiry sweeper, supervisor wake-up on decision, restart-while-parked end to end.

## Phase 4 S2 (approval API, expiry, restart) DONE
- `POST /admin/approvals/{approval_id}/decision`: 404 unknown/foreign tenant, 200 idempotent repeat, 409 conflicting decision / run ended / tool unavailable for edits, 410 expired (system rejection recorded and run woken), 422 edit fails the tool's JSON schema (`jsonschema` now an explicit dependency). Decision append uses a store precondition evaluated inside the per-run lock (no decision yet, grant not late, clock read at write time).
- Injectable `clock` through `create_app` -> runner -> sweeper; expiry sweeper runs at startup and every 30 s; `app.state.expire_pending` for tests.
- Supervisor reads the model from `RunStarted` when a wake-up carries none (approval/expiry wake-ups would otherwise route a Claude run to OpenRouter).
- Runner: rejection/denial/unknown-outcome text rendered plainly (not wrapped as untrusted), denials count toward loop detection, 10 pending approvals per assistant turn.
- Proven end to end: a parked run holds no task (`supervisor.active` empty); API restart while parked then approve runs the tool exactly once; 12 API tests + 3 runner tests added. 119 tests pass on SQLite and Postgres.
- Dashboard: approval events render in the timeline; "awaiting approval" badge. Inbox UI is S5.
- Docs updated: README, ARCHITECTURE (section 4a), SPEC.
- NEXT: S3 cancel + cascade; S4 audit; S5 approvals inbox UI; then S6 delegation.

## Phase 4 S2 hardening + S3 (cancel) DONE
- Advisor fixes: `pending_approvals` excludes runs that already ended and pages by cursor; pass 2 skips calls already answered in pass 1; a decision is answered from the log first (identical repeat 200 even after the run ended, expired always 410).
- LIVE verified with a real model through OpenRouter and the real filesystem MCP server: `fs__write_file` (not read-only) parked under the default policy; approve wrote `approved.txt` with exactly one `ToolCalled`; reject made the model report it plainly, no file written.
- S3: `POST /admin/runs/{id}/cancel` (private tenant only, 404 otherwise, 409 if already ended). `RunSupervisor.cancel` appends `RunCancelled` first (so in-flight appends are refused), then cancels the task, and cascades to unfinished descendants (`<root>.<suffix>`), leaving finished children alone. Works on a log that cannot be folded. SSE closes on `RunCancelled`. Cancelled runs leave no pending approvals.
- 126 tests pass on SQLite and Postgres.
- NEXT: S4 audit view, S5 approvals inbox UI and cancel button, S6 delegation.

## Phase 4 S4 + S5 DONE (audit, inbox UI, cancel button)
- Backend: `GET /admin/approvals` (inbox), `GET /admin/audit` (cursor paging, run-tree filter, type filter, content summarized by default, JSONL export, tenant isolation). 133 tests pass on SQLite and Postgres.
- Frontend: `/approvals` inbox (edit and approve, reject with reason, expiry countdown, injection-flag warning, toast on new request, nav badge), `/audit` table with filter and JSONL download, shared `SiteHeader`, dashboard: Cancel button, "Run file writer" preset (gated), "awaiting approval" badge.
- Verified LIVE in the browser with a real model: file writer run parked, inbox card appeared, Approve in the UI wrote `approved.txt` with one `ToolCalled`, audit page shows the approval events. Screenshots: `docs/parked-run.png`, `docs/approvals-inbox.png`, `docs/audit-log.png`.
- NEXT: S6 delegation (roster, `delegate` tool, spawn/reconcile, escrow budgets, subset tool rule, cascade), S7 exit criterion, S8 planner, S9 task board/tree.

## Call inspector + Stage prototypes (2026-12-01, in progress)
- Exact call inspector DONE: `runtime/call_inspector.py` reconstructs the precise request for any recorded model call (system prompt, messages, tools, params, provider wire body in Anthropic or OpenAI-compatible format, response, usage, cost, latency) from the event log; endpoints `GET /admin/runs/{id}/calls/{event_id}` and public `GET /runs/{id}/calls/{event_id}` (tenant-checked). Dashboard right panel has Inspector (Request / Response / Wire format) and Timeline tabs; `lib/trace.ts` derives spans from events; `components/json-view.tsx`.
- Event timestamps are now tz-aware on every read path (SQLite dropped tzinfo, which skewed durations by the local UTC offset). 140 backend tests pass.
- The lane/flow canvas (`trace-canvas.tsx`) was rejected by the user ("didnt like"). Replacement under evaluation: animated mascot "Stage". Prototypes at `/lab` (2D SVG + motion vs 3D three.js), both driven by the same scripted scenarios in `lib/stage-script.ts` (`stateAt(scenario, t)`); the real product will feed the same state from run events. `/lab?view=2d|3d|both&scenario=mcp|approval|two|flag&t=<ms>&paused=1` for deterministic shots. Screenshots in `docs/lab-*.png`.
- Pending user decision: 2D vs 3D mascot, whether to delete the flow canvas, then wire the chosen Stage to real run events.

## Stage wired to real runs (2026-12-01)
- User chose BOTH renderers. `LiveStage` (components/stage/live-stage.tsx) replaces the flow canvas in the dashboard: 2D/3D toggle, play/pause/replay/speed/scrubber, "Live" jump. `lib/stage-live.ts` (the director) turns real events into a timed scenario (fixed readable durations; approval waits stay open-ended while pending; a live playhead speeds up when it falls behind). MCP servers appear on the stage as tools get used (any number). Clicking the bot, model, a server, the reviewer desk, or any packet opens that call in the inspector. Deleted `trace-canvas.tsx` and `hero-scene.tsx`. `/lab` stays for scripted demos.
- Verified in the browser with a real OpenRouter run: bot thinks, parks with "?" and glowing reviewer desk, approve resumes, fs server rack appears, bot celebrates, packet and node clicks open the exact request. Screenshots: `docs/stage-live-*.png`, `docs/stage-click-inspector.png`.
- Not yet done: show connected-but-unused MCP servers on the stage (seed from Connections); mascot polish; replay of long runs is capped by fixed beat durations.
