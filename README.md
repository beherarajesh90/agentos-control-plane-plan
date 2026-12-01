# AgentOS

An open, self-hosted, vendor-neutral control plane for AI agent teams. Agents run durably, call tools through the Model Context Protocol (MCP), and every step they take is recorded as an event you can watch live, audit and replay.

> Status: work in progress. Phases 1 to 3 are done; phase 4 is in progress: the approval gate, cancel, audit log and the approvals inbox (slices S0 to S5) work; multi-agent delegation is next. See [docs/PROGRESS.md](docs/PROGRESS.md) for the live build log and [docs/PHASE4-DESIGN.md](docs/PHASE4-DESIGN.md) for the design.

## Why this exists

Closed agent products (for example Grok Bot) are rented black boxes tied to one model vendor. AgentOS is the open alternative: you choose the model providers, you decide which tools each agent may use, and you can see and replay everything an agent did.

## What works today

| Area | Capability |
|---|---|
| Runtime | Event-sourced agent loop with step, token and cost budgets, loop detection, tool allowlists, and crash-safe resume (state is rebuilt from the event log) |
| Providers | Anthropic (Claude) and any OpenAI-compatible API such as OpenRouter, behind one provider interface |
| MCP | Connect any MCP server (stdio or HTTP); tools appear namespaced as `server__tool` and are granted to agents by allowlist |
| MCP server | AgentOS itself is an MCP server (`/mcp`): start runs and read status from other MCP clients |
| Approvals | Fail-closed tool policy: un-annotated tools wait for a human; read-only tools run freely; rules allow, require or deny by glob. Parked runs hold no task and survive restarts; decisions are idempotent; gated tools run at most once; approvals expire |
| Security | Tenant isolation (`demo` vs `private`), admin token, encrypted secret vault, prompt-injection wrapping of tool output, subprocess environment isolation, rate and concurrency limits |
| Dashboard | Live run list, an animated "Stage" where a mascot bot calls the model and MCP servers (2D SVG or 3D three.js, with replay), click-through call inspector (exact request, response, wire body, cost, latency), event timeline, approvals inbox (edit and approve, reject, expiry countdown), audit log with JSONL export, run cancel, Connections page for MCP servers and secrets, 3D hero (three.js) |
| API | REST plus Server-Sent Events with heartbeat and `Last-Event-ID` resume |

## Documentation

| Document | What it covers |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design: components, event model, run lifecycle, tenancy, security model |
| [docs/TECH-STACK.md](docs/TECH-STACK.md) | Every technology used and why it was chosen |
| [docs/PHASE4-DESIGN.md](docs/PHASE4-DESIGN.md) | Phase 4 design: approvals, delegation, planner, audit |
| [docs/SPEC.md](docs/SPEC.md) | Requirements, API reference, configuration, event catalogue, roadmap |
| [docs/PROGRESS.md](docs/PROGRESS.md) | Chronological build log, decisions, open items |

## Quick start (local, Windows or Unix)

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22+, pnpm. Docker is optional (Postgres).

```bash
# 1. Backend
cd backend
uv sync

# 2. Put provider keys in a root-level .env (gitignored), for example:
#    OPENROUTER_API_KEY=sk-or-...
#    ANTHROPIC_API_KEY=sk-ant-...        (optional)

# 3. Start the API (dev admin token shown; use a long random value for anything shared)
ADMIN_TOKEN=devtoken uv run uvicorn agentos.api.app:app --port 8000 --env-file ../.env

# 4. Dashboard (second terminal)
cd frontend
pnpm install
pnpm dev            # http://localhost:3000
```

On PowerShell set the token with `$env:ADMIN_TOKEN="devtoken"` before step 3.

Try it:

1. Open http://localhost:3000 and press **Start demo run**: a scripted agent calls a tool; watch the graph and timeline fill in live. No API key needed.
2. Open **Connections**, enter the admin token, and connect an MCP server, for example the filesystem server: command `npx` (on Windows `npx.cmd`), args `-y @modelcontextprotocol/server-filesystem <a-folder>`.
3. Back on the dashboard choose **Private**, pick a model (`openrouter/free` needs only an OpenRouter key) and press **Run file reader** (read-only tools run freely).
4. Press **Run file writer**: the write tool is not read-only, so the run pauses. Open **Approvals**, edit the arguments if you like, and approve or reject; the run resumes. **Audit** shows every step.

## Tests

```bash
cd backend
uv run pytest -q                       # SQLite, no network
# against Postgres (docker compose up -d first; host port 5433):
TEST_DATABASE_URL=postgresql+asyncpg://agentos:agentos@localhost:5433/agentos uv run pytest -q
```

Frontend checks: `pnpm exec tsc --noEmit`, `pnpm exec eslint src`, `pnpm build`.

## Repository layout

```
backend/src/agentos/
  events/      Event schema and append-only store (SQLite or Postgres), pub/sub
  llm/         Provider interface, Anthropic and OpenAI-compatible providers, pricing
  runtime/     Agent loop (runner), tool registry
  mcp/         MCP client manager, secret vault and server configs, platform MCP server
  governance/  Prompt-injection defense; approval policy and decision helpers
  orchestrator/ Run supervisor (one task per run, wake-ups, shutdown)
  api/         FastAPI app: public, admin and MCP endpoints
  demo.py      Zero-cost scripted agent for the public demo
backend/tests/ Pytest suite (runtime, API, MCP, tenancy, providers)
frontend/      Next.js dashboard
docs/          Documentation and screenshots
docker-compose.yml   Postgres with pgvector for local development
```

## Security notes

- The admin API can start subprocesses (stdio MCP servers) and store secrets. It is disabled unless `ADMIN_TOKEN` is set. Never expose it without TLS and a strong token.
- Public (`demo`) runs can only use a scripted agent with built-in tools. Private runs need the admin token.
- Free OpenRouter models may log prompts. Do not send sensitive data through them.
- Secrets are encrypted at rest (Fernet) and are write-only through the API.

## License

Not yet chosen.
