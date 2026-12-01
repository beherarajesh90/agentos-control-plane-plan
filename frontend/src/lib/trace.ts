import type { AgentEvent } from "@/lib/api";

/**
 * A trace turns the flat event log into spans (one per call or decision) laid out on lanes.
 * Everything is derived from events, so the canvas is the same live or replayed.
 */
export type SpanKind = "goal" | "llm" | "tool" | "approval" | "result" | "guard";
export type SpanStatus = "ok" | "error" | "running" | "waiting" | "rejected" | "cancelled";

export interface Span {
  id: string;
  kind: SpanKind;
  lane: string;
  title: string;
  detail: string;
  status: SpanStatus;
  col: number;
  stack: number; // vertical slot inside its lane when several spans share a column
  startTs: string;
  endTs?: string;
  durationMs?: number;
  tokensIn?: number;
  tokensOut?: number;
  costUsd?: number;
  events: AgentEvent[]; // the events that make up this span, in order
  llmEventId?: string; // LLMCalled event id: key for the exact-request lookup
  model?: string;
  toolCallId?: string;
  approvalId?: string;
}

export type EdgeKind = "request" | "call" | "approval" | "return" | "result";
export interface TraceEdge {
  id: string;
  source: string;
  target: string;
  kind: EdgeKind;
  active: boolean; // data is flowing now
}

export interface Trace {
  spans: Span[];
  edges: TraceEdge[];
  lanes: { name: string; stacks: number; sub?: string }[];
  columns: number;
  live: boolean;
}

const ms = (a: string, b: string) => Math.max(0, new Date(b).getTime() - new Date(a).getTime());
const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const preview = (v: unknown) => clip(typeof v === "string" ? v : JSON.stringify(v), 56);

function laneOf(toolName: string): string {
  const i = toolName.indexOf("__");
  return i > 0 ? toolName.slice(0, i) : "tools";
}

export function buildTrace(events: AgentEvent[], live: boolean): Trace {
  const spans: Span[] = [];
  const byId = new Map<string, Span>();
  const approvalByCall = new Map<string, Span>(); // tool_call_id -> approval span (this turn)
  const toolByCall = new Map<string, Span>();
  const turns: { llm: Span; items: Span[] }[] = [];
  let step: AgentEvent | null = null;
  let current: Span | null = null; // the LLM span being awaited
  let llmCount = 0;
  let turnMaxCol = 0;
  let goal: Span | null = null;

  const add = (s: Span) => {
    spans.push(s);
    byId.set(s.id, s);
    return s;
  };

  for (const e of events) {
    const p = e.payload;
    switch (e.type) {
      case "RunStarted":
        goal = add({
          id: e.event_id, kind: "goal", lane: "You", title: "Goal", detail: clip(String(p.goal), 90),
          status: "ok", col: 0, stack: 0, startTs: e.ts, events: [e],
        });
        break;
      case "StepStarted": {
        step = e;
        llmCount += 1;
        turnMaxCol += 1;
        approvalByCall.clear();
        toolByCall.clear();
        current = add({
          id: `llm-${e.event_id}`, kind: "llm", lane: "LLM", title: `Model call ${llmCount}`,
          detail: "waiting for the model", status: "running", col: turnMaxCol, stack: 0,
          startTs: e.ts, events: [e],
        });
        turns.push({ llm: current, items: [] });
        break;
      }
      case "LLMCalled": {
        if (!current) break;
        const r = p.response;
        const calls = (r.tool_calls ?? []) as { name: string }[];
        current.status = "ok";
        current.endTs = e.ts;
        current.durationMs = step ? ms(step.ts, e.ts) : undefined;
        current.tokensIn = r.usage.input_tokens;
        current.tokensOut = r.usage.output_tokens;
        current.costUsd = p.cost_usd;
        current.llmEventId = e.event_id;
        current.detail = calls.length
          ? `calls ${calls.map((c) => c.name).join(", ")}`
          : r.text ? `answers: ${clip(r.text, 70)}` : "empty reply";
        current.model = String(p.request?.model ?? "");
        current.events.push(e);
        break;
      }
      case "ApprovalRequested": {
        const turn = turns.at(-1);
        if (!turn) break;
        const s = add({
          id: e.event_id, kind: "approval", lane: "Human", title: "Approval",
          detail: `${p.call.name} · ${preview(p.call.arguments)}`, status: "waiting",
          col: turn.llm.col + 1, stack: 0, startTs: e.ts, events: [e], approvalId: e.event_id,
          toolCallId: p.tool_call_id,
        });
        approvalByCall.set(p.tool_call_id, s);
        turn.items.push(s);
        turnMaxCol = Math.max(turnMaxCol, s.col);
        break;
      }
      case "ApprovalGranted":
      case "ApprovalRejected": {
        const s = byId.get(p.approval_id);
        if (!s) break;
        const granted = e.type === "ApprovalGranted";
        s.status = granted ? "ok" : "rejected";
        s.endTs = e.ts;
        s.durationMs = ms(s.startTs, e.ts);
        const edited = granted && JSON.stringify(p.arguments) !== JSON.stringify(p.original_arguments);
        s.detail = granted
          ? `approved by ${p.decided_by}${edited ? " · arguments edited" : ""}`
          : `rejected by ${p.decided_by}${p.reason ? `: ${p.reason}` : ""}`;
        s.events.push(e);
        break;
      }
      case "ToolCalled": {
        const turn = turns.at(-1);
        if (!turn) break;
        const call = p.call;
        const appr = approvalByCall.get(call.id);
        const col = (appr?.col ?? turn.llm.col) + 1;
        const s = add({
          id: e.event_id, kind: "tool", lane: laneOf(call.name),
          title: call.name.includes("__") ? call.name.split("__").slice(1).join("__") : call.name,
          detail: preview(call.arguments), status: "running", col, stack: 0, startTs: e.ts,
          events: [e], toolCallId: call.id, approvalId: p.approval_id,
        });
        toolByCall.set(call.id, s);
        turn.items.push(s);
        turnMaxCol = Math.max(turnMaxCol, col);
        break;
      }
      case "ToolResult": {
        const turn = turns.at(-1);
        let s = toolByCall.get(p.tool_call_id);
        if (!s && turn) {
          // Refused before running (rejected, denied, over the cap): still a call the model made.
          const appr = approvalByCall.get(p.tool_call_id);
          const name = String(p.name ?? "tool");
          s = add({
            id: e.event_id, kind: "tool", lane: laneOf(name),
            title: name.includes("__") ? name.split("__").slice(1).join("__") : name,
            detail: "", status: "ok", col: (appr?.col ?? turn.llm.col) + 1, stack: 0, startTs: e.ts,
            events: [], toolCallId: p.tool_call_id,
          });
          toolByCall.set(p.tool_call_id, s);
          turn.items.push(s);
          turnMaxCol = Math.max(turnMaxCol, s.col);
        }
        if (!s) break;
        s.endTs = e.ts;
        s.durationMs = s.events.length ? ms(s.startTs, e.ts) : 0;
        s.status = p.rejected ? "rejected" : p.is_error ? "error" : "ok";
        s.detail = clip(String(p.content).replace(/\s+/g, " "), 90);
        s.events.push(e);
        break;
      }
      case "BudgetExceeded":
      case "LoopDetected":
        add({
          id: e.event_id, kind: "guard", lane: "Guard", title: e.type === "LoopDetected" ? "Loop stopped" : "Budget stopped",
          detail: clip(String(p.reason ?? ""), 80), status: "error", col: turnMaxCol + 1, stack: 0,
          startTs: e.ts, events: [e],
        });
        break;
      case "RunCompleted":
      case "RunFailed":
      case "RunCancelled": {
        const ok = e.type === "RunCompleted";
        add({
          id: e.event_id, kind: "result", lane: "You",
          title: ok ? "Answer" : e.type === "RunFailed" ? "Run failed" : "Run cancelled",
          detail: clip(String(ok ? p.text : p.reason ?? p.by ?? ""), 90),
          status: ok ? "ok" : e.type === "RunFailed" ? "error" : "cancelled",
          col: Math.max(turnMaxCol, ...spans.filter((s) => s.kind === "guard").map((s) => s.col)) + 1,
          stack: 0, startTs: e.ts, events: [e],
        });
        break;
      }
    }
  }

  // A turn that never produced a model reply yet shows its waiting card; nothing else to fix up.
  // Stack spans that share a lane and column so cards never overlap.
  const slot = new Map<string, number>();
  for (const s of spans) {
    const key = `${s.lane}|${s.col}`;
    s.stack = slot.get(key) ?? 0;
    slot.set(key, s.stack + 1);
  }

  const edges: TraceEdge[] = [];
  const link = (a: Span, b: Span, kind: EdgeKind) =>
    edges.push({
      id: `${a.id}>${b.id}`, source: a.id, target: b.id, kind,
      active: live && (b.status === "running" || b.status === "waiting"),
    });
  const result = spans.find((s) => s.kind === "result");
  turns.forEach((t, i) => {
    if (i === 0 && goal) link(goal, t.llm, "request");
    for (const s of t.items) {
      if (s.kind === "approval") link(t.llm, s, "approval");
      else {
        const appr = s.toolCallId ? [...t.items].find((x) => x.kind === "approval" && x.toolCallId === s.toolCallId) : undefined;
        link(appr ?? t.llm, s, "call");
      }
    }
    const next = turns[i + 1];
    const tail = t.items.filter((s) => s.kind === "tool" || (s.kind === "approval" && s.status === "rejected"));
    const ends = tail.length ? tail : [];
    if (next) {
      for (const s of ends) link(s, next.llm, "return");
      if (!ends.length) link(t.llm, next.llm, "return");
    } else if (result) {
      for (const s of ends) link(s, result, "result");
      if (!ends.length) link(t.llm, result, "result");
    }
  });
  for (const g of spans.filter((s) => s.kind === "guard")) {
    const last = turns.at(-1);
    if (last) link(last.items.at(-1) ?? last.llm, g, "result");
    if (result) link(g, result, "result");
  }

  const order = ["You", "LLM", "Guard", "Human"];
  const lanes = [...new Set(spans.map((s) => s.lane))]
    .sort((a, b) => {
      const ra = order.indexOf(a), rb = order.indexOf(b);
      // You, LLM, then tool servers, then Human, Guard last
      const rank = (x: string, r: number) => (r === -1 ? 2 : x === "Human" ? 3 : x === "Guard" ? 4 : r);
      return rank(a, ra) - rank(b, rb) || a.localeCompare(b);
    })
    .map((name) => ({
      name,
      stacks: Math.max(1, ...spans.filter((s) => s.lane === name).map((s) => s.stack + 1)),
      sub: name === "LLM" ? spans.find((s) => s.model)?.model : undefined,
    }));
  return { spans, edges, lanes, columns: Math.max(0, ...spans.map((s) => s.col)) + 1, live };
}

export function fmtMs(n?: number): string {
  if (n === undefined) return "";
  return n < 1000 ? `${n} ms` : `${(n / 1000).toFixed(n < 10_000 ? 2 : 1)} s`;
}
export function fmtCost(n?: number): string {
  if (n === undefined || n === 0) return "";
  return n < 0.01 ? `$${n.toFixed(5)}` : `$${n.toFixed(3)}`;
}
