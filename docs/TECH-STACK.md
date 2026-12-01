# Technology stack

Versions are those installed at the time of writing (see `backend/uv.lock` and `frontend/pnpm-lock.yaml` for exact pins).

## Backend

| Technology | Role | Why |
|---|---|---|
| Python 3.12 | Language | Strongest ecosystem for AI engineering; the owner's preferred language |
| uv | Package and environment manager | Fast, lockfile-based installs |
| FastAPI + Uvicorn | HTTP API, SSE, ASGI mounting | Async-first, typed request models, easy to mount the MCP ASGI app |
| Pydantic v2 | Data models and validation | Event, request and config schemas; strict server-side caps on user input |
| SQLAlchemy 2 (async) | Persistence | One code path for SQLite and Postgres |
| aiosqlite / asyncpg | DB drivers | SQLite for dev and tests, Postgres for production |
| Postgres 16 with pgvector | Production database | Event log now, vector search for RAG in a later phase (image `pgvector/pgvector:pg16`) |
| `mcp` Python SDK 2.3 | MCP client and server | Official protocol implementation; v2 renamed `FastMCP` to `MCPServer` |
| `anthropic` SDK 2.15 | Claude provider | Official SDK |
| `openai` SDK 3.x | OpenAI-compatible provider | Talks to OpenRouter and any compatible endpoint |
| `cryptography` (Fernet) | Secret vault | Authenticated encryption for stored secrets |
| python-dotenv | `.env` loading | Required by `uvicorn --env-file` |
| pytest, pytest-asyncio, httpx | Tests | Async tests and in-process ASGI clients |
| ruff | Lint | Configured in `pyproject.toml` |

Deliberately built from scratch (no CrewAI, AutoGen or LangGraph): the agent runtime, orchestration, event store and governance, because those are the parts this project exists to demonstrate. The MCP protocol itself is not hand-rolled.

## Frontend

| Technology | Role |
|---|---|
| Next.js 16 (App Router, Turbopack) and React 19 | Application framework |
| TypeScript | Type safety |
| Tailwind CSS 4 + shadcn/ui (Radix primitives) | Styling and components |
| `@xyflow/react` 13 (React Flow) | Live agent graph |
| three.js with `@react-three/fiber` and `drei` | 3D agent-network hero (lazy loaded) |
| motion | Timeline animation |
| `@tanstack/react-query` | Server state and polling |
| lucide-react | Icons |
| Also installed for upcoming views | recharts, cmdk, sonner, lenis |

Planned UI additions (decided, not yet installed): 21st.dev components via the shadcn CLI and one or two Magic UI effects.

## Infrastructure and tooling

| Technology | Role |
|---|---|
| Docker Compose | Local Postgres with pgvector (host port 5433) |
| Git and GitHub | Source control; repo `agentos-control-plane-plan` |
| Playwright (via MCP in the dev environment) | Browser verification of the dashboard |
| Deployment (deferred) | Planned: Oracle Cloud Always Free VM with Docker Compose, Caddy, Terraform and GitHub Actions; dashboard on Vercel. Postponed by decision. |

## Model providers

| Provider | Models in the pricing table | Notes |
|---|---|---|
| Anthropic | `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` | Implemented to the current API; not yet verified live |
| OpenRouter (OpenAI-compatible) | `openrouter/free` | Verified live; routes to a free model per request; free endpoints may log prompts |

Prices (USD per million tokens, input/output) live in `backend/src/agentos/llm/pricing.py`: opus 4/20, sonnet 2/10, haiku 0.10/0.50, `openrouter/free` 0/0.

## Planned technology (not built yet)

Orchestration and approvals (phase 4); RAG with pgvector, hybrid search, reranking and GraphRAG; agent memory; an eval harness with trajectory and retrieval metrics; Code Mode execution (agents write code against a typed API of MCP tools, run in a sandbox); A2A protocol interop; a Jev-style fast decision model behind a `DecisionModel` interface; a LoRA fine-tune served with vLLM; OpenTelemetry tracing.
