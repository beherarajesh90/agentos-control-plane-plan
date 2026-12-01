# AgentOS progress log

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
- Windows 11, Python 3.12.7, uv 0.12.3, Node 26.13.1, pnpm 10.33.2, git 2.45.
- **Docker not installed.** Needed from phase 2 (Postgres/Redis local, sandboxes). Dev uses SQLite until then.
- pytest basetemp set to `.pytest_tmp` (system temp dir gave PermissionError).

## Status
| Phase | State |
|---|---|
| 1 Foundation | In progress: event store, LLM interface, runner, tests done (11 pass). Remaining: example toy agents CLI, Anthropic smoke test, README |
| 2 Visibility + cloud deploy | Not started (FastAPI + SSE, Next.js dashboard, deploy) |
| 3-10 | Not started |

## Done so far (phase 1)
- `backend/src/agentos/events/{schema,store}.py`: Event model, EventType, append-only store with per-run seq, subscribe (replay then stream).
- `backend/src/agentos/llm/{base,providers}.py`: provider-neutral types, ScriptedProvider, AnthropicProvider, Pricing/cost.
- `backend/src/agentos/runtime/{tools,runner}.py`: ToolRegistry, AgentRunner (budgets, loop detection, tool allowlist, crash-safe resume via `rebuild`).
- `backend/tests/test_runtime.py`: 11 tests (events, causality, permissions, loop, budgets, cost, crash resume, rebuild, subscribe).

## Next
1. Toy agents + CLI demo (`python -m agentos.demo`), Anthropic live smoke test (needs `ANTHROPIC_API_KEY`).
2. Commit phase 1. Start phase 2: FastAPI app + SSE endpoint, Next.js dashboard scaffold with 21st.dev + three.js.
3. Install Docker Desktop (user action) before Postgres/sandbox work.

## Open questions
- Hosting final choice (Fly.io vs AWS) at phase 2 kickoff.
- Jev access/pricing unverified (sources conflict).
- Project name "AgentOS" placeholder; check clashes.
