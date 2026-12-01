"use client";

import { motion, AnimatePresence } from "motion/react";
import { AlertTriangle, Bot, CheckCircle2, Cpu, Play, Wrench, XCircle, type LucideIcon } from "lucide-react";
import type { AgentEvent, EventType } from "@/lib/api";
import { ScrollArea } from "@/components/ui/scroll-area";

const META: Partial<Record<EventType, { icon: LucideIcon; tone: string }>> = {
  RunStarted: { icon: Play, tone: "text-violet-400" },
  StepStarted: { icon: Bot, tone: "text-zinc-400" },
  LLMCalled: { icon: Cpu, tone: "text-violet-300" },
  ToolCalled: { icon: Wrench, tone: "text-cyan-300" },
  ToolResult: { icon: Wrench, tone: "text-cyan-500" },
  RunCompleted: { icon: CheckCircle2, tone: "text-emerald-400" },
  RunFailed: { icon: XCircle, tone: "text-rose-400" },
  ApprovalRequested: { icon: AlertTriangle, tone: "text-amber-300" },
  ApprovalGranted: { icon: CheckCircle2, tone: "text-emerald-300" },
  ApprovalRejected: { icon: XCircle, tone: "text-rose-300" },
  RunCancelled: { icon: XCircle, tone: "text-zinc-400" },
  BudgetExceeded: { icon: AlertTriangle, tone: "text-amber-400" },
  LoopDetected: { icon: AlertTriangle, tone: "text-amber-400" },
};

function summary(e: AgentEvent): string {
  const p = e.payload;
  switch (e.type) {
    case "RunStarted":
      return p.goal;
    case "StepStarted":
      return `step ${p.step}`;
    case "LLMCalled": {
      const r = p.response;
      const calls = r.tool_calls?.length
        ? ` → ${r.tool_calls.map((c: { name: string }) => c.name).join(", ")}`
        : "";
      return `${r.usage.input_tokens + r.usage.output_tokens} tokens${calls}${r.text ? ` · "${r.text}"` : ""}`;
    }
    case "ToolCalled":
      return `${p.call.name}(${JSON.stringify(p.call.arguments)})`;
    case "ToolResult":
      return `${p.is_error ? "error: " : ""}${p.content}`;
    case "ApprovalRequested":
      return `awaiting approval: ${p.call.name}(${JSON.stringify(p.call.arguments)})`;
    case "ApprovalGranted":
      return `approved by ${p.decided_by}`;
    case "ApprovalRejected":
      return `rejected by ${p.decided_by}: ${p.reason ?? ""}`;
    case "RunCompleted":
      return p.text;
    default:
      return p.reason ?? "";
  }
}

export function EventTimeline({ events }: { events: AgentEvent[] }) {
  return (
    <ScrollArea className="h-full">
      <ol className="space-y-2 p-4">
        <AnimatePresence initial={false}>
          {events.map((e) => {
            const m = META[e.type] ?? { icon: Bot, tone: "text-zinc-400" };
            const Icon = m.icon;
            return (
              <motion.li
                key={e.event_id}
                layout
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                className="flex items-start gap-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-3"
              >
                <Icon className={`mt-0.5 size-4 shrink-0 ${m.tone}`} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className={`text-xs font-semibold ${m.tone}`}>{e.type}</span>
                    <span className="font-mono text-[10px] text-zinc-600">#{e.seq}</span>
                  </div>
                  <p className="mt-0.5 break-words font-mono text-xs text-zinc-400">{summary(e)}</p>
                </div>
              </motion.li>
            );
          })}
        </AnimatePresence>
      </ol>
    </ScrollArea>
  );
}
