export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type EventType =
  | "RunStarted" | "StepStarted" | "LLMCalled" | "ToolCalled" | "ToolResult"
  | "MessageSent" | "TaskAssigned" | "ApprovalRequested" | "ApprovalGranted"
  | "ApprovalRejected" | "BudgetExceeded" | "LoopDetected" | "RunCompleted" | "RunFailed"
  | "RunCancelled" | "PlanCreated" | "TaskCompleted";

export const EVENT_TYPES: EventType[] = [
  "RunStarted", "StepStarted", "LLMCalled", "ToolCalled", "ToolResult", "MessageSent",
  "TaskAssigned", "ApprovalRequested", "ApprovalGranted", "ApprovalRejected",
  "BudgetExceeded", "LoopDetected", "RunCompleted", "RunFailed",
  "RunCancelled", "PlanCreated", "TaskCompleted",
];

export interface AgentEvent {
  event_id: string;
  run_id: string;
  agent_id: string | null;
  parent_id: string | null;
  seq: number;
  ts: string;
  type: EventType;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  payload: Record<string, any>;
}

export interface RunSummary {
  run_id: string;
  started_at: string;
  events: number;
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

export const fetchRuns = () => fetch(`${API_URL}/runs`).then((r) => json<RunSummary[]>(r));

export const startRun = (goal: string) =>
  fetch(`${API_URL}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ goal }),
  }).then((r) => json<{ run_id: string }>(r));

export interface CallDetail {
  event_id: string;
  seq: number;
  agent: string | null;
  request: {
    model: string;
    system: string;
    messages: ChatMessage[];
    tools: { name: string; description: string; input_schema: Record<string, unknown> }[];
    max_tokens: number;
    effort: string | null;
    system_hash?: string;
    tools_hash?: string;
  };
  wire: { format: string; endpoint: string; body: Record<string, unknown> };
  response: {
    model: string;
    text: string;
    tool_calls: { id: string; name: string; arguments: Record<string, unknown> }[];
    usage: { input_tokens: number; output_tokens: number };
    stop_reason: string;
    provider_blocks?: Record<string, unknown>[] | null;
  };
  cost_usd: number;
  latency_ms: number | null;
}

export interface ChatMessage {
  role: "user" | "assistant";
  text?: string;
  tool_calls?: { id: string; name: string; arguments: Record<string, unknown> }[];
  tool_results?: { tool_call_id: string; content: string; is_error?: boolean }[];
  provider_blocks?: Record<string, unknown>[];
}

export const fetchPublicCall = (runId: string, eventId: string) =>
  fetch(`${API_URL}/runs/${runId}/calls/${eventId}`).then((r) => json<CallDetail>(r));
