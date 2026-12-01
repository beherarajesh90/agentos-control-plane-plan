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
