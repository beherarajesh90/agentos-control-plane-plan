"use client";

import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDownToLine, ArrowUpFromLine, ChevronRight } from "lucide-react";
import { fetchPublicCall, type CallDetail, type ChatMessage } from "@/lib/api";
import { fetchPrivateCall } from "@/lib/admin-api";
import { fmtCost, fmtMs, type Span } from "@/lib/trace";
import { JsonView } from "@/components/json-view";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";

function Section({ title, hint, children, defaultOpen = true }: { title: string; hint?: string; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="border-b border-zinc-800/80 py-3 last:border-0">
      <button onClick={() => setOpen(!open)} className="group mb-2 flex w-full items-center gap-1.5 text-left" aria-expanded={open}>
        <ChevronRight className={`size-3.5 text-zinc-600 transition-transform group-hover:text-zinc-300 ${open ? "rotate-90" : ""}`} />
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">{title}</h3>
        {hint && <span className="ml-auto text-[10.5px] text-zinc-600">{hint}</span>}
      </button>
      {open && children}
    </section>
  );
}

function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[7.5rem_1fr] gap-x-3 gap-y-1 text-xs">
      {rows.filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-zinc-500">{k}</dt>
          <dd className="min-w-0 break-words font-mono tabular-nums text-zinc-200">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function Pre({ children, tone = "plain" }: { children: string; tone?: "plain" | "error" }) {
  return (
    <pre className={`max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md border bg-zinc-950/80 p-3 font-mono text-[11.5px] leading-relaxed
      ${tone === "error" ? "border-rose-900/60 text-rose-200" : "border-zinc-800 text-zinc-300"}`}>{children}</pre>
  );
}

function Segmented<T extends string>({ value, options, onChange }: { value: T; options: { id: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="flex gap-0.5 rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
      {options.map((o) => (
        <button key={o.id} role="tab" aria-selected={value === o.id} onClick={() => onChange(o.id)}
          className={`flex-1 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${value === o.id ? "bg-zinc-800 text-zinc-100" : "text-zinc-500 hover:text-zinc-300"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

const ROLE_TONE = { user: "bg-sky-500/15 text-sky-300", assistant: "bg-violet-500/15 text-violet-300" } as const;

function Message({ m, i }: { m: ChatMessage; i: number }) {
  const [open, setOpen] = useState(true);
  const parts = (m.text ? 1 : 0) + (m.tool_calls?.length ?? 0) + (m.tool_results?.length ?? 0);
  return (
    <div className="rounded-md border border-zinc-800 bg-zinc-950/60">
      <button onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left" aria-expanded={open}>
        <span className="font-mono text-[10.5px] tabular-nums text-zinc-600">#{i + 1}</span>
        <span className={`rounded px-1.5 py-0.5 text-[10.5px] font-medium ${ROLE_TONE[m.role]}`}>{m.role}</span>
        <span className="text-[11px] text-zinc-500">
          {m.tool_results?.length ? `${m.tool_results.length} tool result${m.tool_results.length > 1 ? "s" : ""}` : m.tool_calls?.length ? "tool call" : "text"}
        </span>
        {m.provider_blocks && <Badge variant="outline" className="ml-auto text-[10px]">{m.provider_blocks.length} provider blocks replayed</Badge>}
        <ChevronRight className={`size-3.5 text-zinc-600 transition-transform ${open ? "rotate-90" : ""} ${m.provider_blocks ? "" : "ml-auto"}`} />
      </button>
      {open && parts > 0 && (
        <div className="space-y-2 border-t border-zinc-800 p-2.5">
          {m.text && <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-200">{m.text}</p>}
          {m.tool_calls?.map((c) => (
            <div key={c.id} className="rounded border border-cyan-500/25 bg-cyan-500/5 p-2">
              <p className="mb-1 flex items-center gap-1.5 font-mono text-[11px] text-cyan-300"><ArrowUpFromLine className="size-3" /> tool_use <b className="font-medium">{c.name}</b>
                <span className="text-zinc-600">id {c.id}</span></p>
              <JsonView value={c.arguments} maxHeight="10rem" />
            </div>
          ))}
          {m.tool_results?.map((r) => (
            <div key={r.tool_call_id} className={`rounded border p-2 ${r.is_error ? "border-rose-500/30 bg-rose-500/5" : "border-zinc-700 bg-zinc-900/60"}`}>
              <p className="mb-1 flex items-center gap-1.5 font-mono text-[11px] text-zinc-400"><ArrowDownToLine className="size-3" /> tool_result
                <span className="text-zinc-600">for {r.tool_call_id}</span>{r.is_error && <span className="text-rose-300">error</span>}</p>
              <Pre tone={r.is_error ? "error" : "plain"}>{r.content}</Pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function LlmView({ runId, span, admin }: { runId: string; span: Span; admin: boolean }) {
  const [tab, setTab] = useState<"request" | "response" | "wire">("request");
  const q = useQuery<CallDetail>({
    queryKey: ["call", runId, span.llmEventId, admin],
    queryFn: () => (admin ? fetchPrivateCall(runId, span.llmEventId as string) : fetchPublicCall(runId, span.llmEventId as string)),
    enabled: !!span.llmEventId, retry: false, staleTime: Infinity,
  });
  if (!span.llmEventId)
    return <p className="p-4 text-sm text-zinc-400">The request is being sent. Details appear when the model replies.</p>;
  if (q.isPending) return <p className="p-4 text-sm text-zinc-500">Reconstructing the exact request…</p>;
  if (q.isError) return <p className="p-4 text-sm text-rose-400">{(q.error as Error).message}</p>;
  const d = q.data;
  const r = d.request;
  const u = d.response.usage;
  return (
    <div className="space-y-3 p-4">
      <Segmented value={tab} onChange={setTab} options={[
        { id: "request", label: "Request" }, { id: "response", label: "Response" }, { id: "wire", label: "Wire format" }]} />
      {tab === "request" && (
        <>
          <Section title="System prompt" hint={r.system ? `${r.system.length} chars` : "none"}>
            {r.system ? <Pre>{r.system}</Pre> : <p className="text-xs text-zinc-500">No system prompt.</p>}
          </Section>
          <Section title={`Messages (${r.messages.length})`} hint="in the order the model reads them">
            <div className="space-y-1.5">{r.messages.map((m, i) => <Message key={i} m={m} i={i} />)}</div>
          </Section>
          <Section title={`Tools offered (${r.tools.length})`} defaultOpen={false}>
            <div className="space-y-1.5">
              {r.tools.map((t) => (
                <details key={t.name} className="rounded border border-zinc-800 bg-zinc-950/60 px-2.5 py-1.5">
                  <summary className="cursor-pointer font-mono text-xs text-cyan-300">{t.name}</summary>
                  <p className="my-1.5 text-xs text-zinc-400">{t.description}</p>
                  <JsonView value={t.input_schema} defaultOpen={false} maxHeight="12rem" />
                </details>
              ))}
              {r.tools.length === 0 && <p className="text-xs text-zinc-500">No tools offered.</p>}
            </div>
          </Section>
          <Section title="Parameters">
            <KV rows={[["model", r.model], ["max_tokens", r.max_tokens], ["effort", r.effort ?? "default"], ["system hash", r.system_hash], ["tools hash", r.tools_hash]]} />
          </Section>
        </>
      )}
      {tab === "response" && (
        <>
          <Section title="Reply">
            {d.response.text ? <Pre>{d.response.text}</Pre> : <p className="text-xs text-zinc-500">No text; the model only asked for tools.</p>}
          </Section>
          {d.response.tool_calls.length > 0 && (
            <Section title={`Tool calls requested (${d.response.tool_calls.length})`}>
              <div className="space-y-2">
                {d.response.tool_calls.map((c) => (
                  <div key={c.id} className="rounded border border-cyan-500/25 bg-cyan-500/5 p-2">
                    <p className="mb-1 font-mono text-[11px] text-cyan-300">{c.name} <span className="text-zinc-600">id {c.id}</span></p>
                    <JsonView value={c.arguments} maxHeight="10rem" />
                  </div>
                ))}
              </div>
            </Section>
          )}
          <Section title="Usage and timing">
            <KV rows={[
              ["input tokens", u.input_tokens], ["output tokens", u.output_tokens], ["total", u.input_tokens + u.output_tokens],
              ["cost", fmtCost(d.cost_usd) || "$0 (free or unpriced)"], ["latency", d.latency_ms === null ? "" : fmtMs(d.latency_ms)],
              ["stop reason", d.response.stop_reason], ["model answered", d.response.model],
            ]} />
          </Section>
          {d.response.provider_blocks && (
            <Section title="Raw provider blocks" hint="replayed unchanged next turn" defaultOpen={false}>
              <JsonView value={d.response.provider_blocks} defaultOpen={false} />
            </Section>
          )}
        </>
      )}
      {tab === "wire" && (
        <>
          <p className="text-xs leading-relaxed text-zinc-400">
            The body below is what the provider adapter sends: <code className="font-mono text-zinc-200">{d.wire.endpoint}</code> in{" "}
            <span className="text-zinc-200">{d.wire.format}</span> format, rebuilt from the recorded events.
          </p>
          <JsonView value={d.wire.body} maxHeight="36rem" />
        </>
      )}
    </div>
  );
}

function ToolView({ span }: { span: Span }) {
  const called = span.events.find((e) => e.type === "ToolCalled");
  const result = span.events.find((e) => e.type === "ToolResult");
  const call = called?.payload.call as { name: string; arguments: Record<string, unknown> } | undefined;
  const rp = result?.payload;
  const rejected = !!rp?.rejected;
  return (
    <div className="space-y-1 p-4">
      <Section title="Call">
        <KV rows={[["tool", span.lane === "tools" ? span.title : `${span.lane}__${span.title}`], ["tool_call_id", span.toolCallId], ["started", called && new Date(called.ts).toLocaleTimeString()], ["duration", fmtMs(span.durationMs)]]} />
        {call && <div className="mt-2"><JsonView value={call.arguments} maxHeight="14rem" /></div>}
        {!called && <p className="mt-2 text-xs text-zinc-500">This call never ran.</p>}
      </Section>
      {span.approvalId && (
        <Section title="Approval" hint="ran only after a human said yes">
          <KV rows={[["approval id", span.approvalId]]} />
        </Section>
      )}
      {rp && (
        <Section title={rejected ? "Refused" : rp.is_error ? "Error result" : "Result returned to the model"}>
          {rp.reviewer_note && <p className="mb-2 rounded border border-amber-500/30 bg-amber-500/5 p-2 text-xs text-amber-200">{String(rp.reviewer_note)}</p>}
          <Pre tone={rp.is_error ? "error" : "plain"}>{String(rp.content)}</Pre>
          {Array.isArray(rp.flags) && rp.flags.length > 0 && (
            <p className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-rose-300">
              Injection heuristics matched:{rp.flags.map((f: string) => <Badge key={f} variant="destructive">{f}</Badge>)}
              <span className="text-zinc-500">The model saw this wrapped as untrusted data.</span>
            </p>
          )}
        </Section>
      )}
      {!rp && <p className="text-xs text-violet-300">Waiting for the tool to return…</p>}
    </div>
  );
}

function ApprovalView({ span }: { span: Span }) {
  const req = span.events.find((e) => e.type === "ApprovalRequested");
  const dec = span.events.find((e) => e.type === "ApprovalGranted" || e.type === "ApprovalRejected");
  const p = req?.payload;
  return (
    <div className="space-y-1 p-4">
      <Section title="Request">
        <KV rows={[
          ["tool", p?.call.name], ["policy", p ? `${p.policy.action} (${p.policy.rule ? `rule ${p.policy.rule}` : p.policy.source})` : ""],
          ["expires", p && new Date(p.expires_at).toLocaleString()], ["waited", fmtMs(span.durationMs)],
        ]} />
        {p && <div className="mt-2"><JsonView value={p.call.arguments} maxHeight="12rem" /></div>}
        {(p?.context?.recent_flags?.length ?? 0) > 0 && (
          <p className="mt-2 text-xs text-rose-300">Earlier suspicious content: {(p?.context?.recent_flags as string[]).join(", ")}</p>
        )}
      </Section>
      <Section title="Decision">
        {dec ? (
          <>
            <KV rows={[
              ["outcome", dec.type === "ApprovalGranted" ? "approved" : "rejected"], ["by", dec.payload.decided_by], ["reason", dec.payload.reason],
              ["at", new Date(dec.ts).toLocaleTimeString()],
            ]} />
            {dec.type === "ApprovalGranted" && JSON.stringify(dec.payload.arguments) !== JSON.stringify(dec.payload.original_arguments) && (
              <div className="mt-2 space-y-1">
                <p className="text-xs text-amber-300">Arguments were edited before approval:</p>
                <JsonView value={dec.payload.arguments} maxHeight="10rem" />
              </div>
            )}
          </>
        ) : <p className="text-xs text-amber-300">Waiting for a human. The run is paused and holds no resources.</p>}
      </Section>
    </div>
  );
}

function TextView({ span }: { span: Span }) {
  const e = span.events[0];
  const text = String(e?.payload.goal ?? e?.payload.text ?? e?.payload.reason ?? e?.payload.by ?? "");
  const totals = e?.payload;
  return (
    <div className="space-y-1 p-4">
      <Section title={span.title}><Pre>{text || "(empty)"}</Pre></Section>
      {totals?.total_tokens !== undefined && (
        <Section title="Run totals"><KV rows={[["tokens", totals.total_tokens], ["cost", fmtCost(totals.total_cost_usd) || "$0"]]} /></Section>
      )}
      {e?.type === "RunStarted" && <Section title="Agent" defaultOpen={false}><JsonView value={e.payload.agent} defaultOpen={false} /></Section>}
    </div>
  );
}

const STATUS_TONE: Record<string, string> = { ok: "text-emerald-400", error: "text-rose-400", rejected: "text-rose-400", running: "text-violet-300", waiting: "text-amber-300", cancelled: "text-zinc-400" };

export function Inspector({ runId, span, admin }: { runId: string | null; span: Span | null; admin: boolean }) {
  if (!runId || !span)
    return (
      <div className="grid h-full place-items-center p-8 text-center">
        <p className="max-w-56 text-sm leading-relaxed text-zinc-500">
          Click any card on the canvas to see exactly what was sent, what came back, and what it cost.
          <span className="mt-2 block text-xs text-zinc-600">← → steps through the calls.</span>
        </p>
      </div>
    );
  return (
    <ScrollArea className="h-full">
      <header className="sticky top-0 z-10 border-b border-zinc-800 bg-zinc-950/95 px-4 py-3 backdrop-blur">
        <div className="flex items-center justify-between gap-2">
          <h2 className="truncate font-mono text-sm font-medium text-zinc-100">{span.title}</h2>
          <span className={`text-xs font-medium ${STATUS_TONE[span.status]}`}>{span.status}</span>
        </div>
        <p className="mt-0.5 text-[11px] text-zinc-500">
          {span.kind} · lane {span.lane}
          {span.durationMs !== undefined && ` · ${fmtMs(span.durationMs)}`}
          {span.tokensIn !== undefined && ` · ${span.tokensIn} → ${span.tokensOut} tokens`}
          {fmtCost(span.costUsd) && ` · ${fmtCost(span.costUsd)}`}
        </p>
      </header>
      {span.kind === "llm" && <LlmView runId={runId} span={span} admin={admin} />}
      {span.kind === "tool" && <ToolView span={span} />}
      {span.kind === "approval" && <ApprovalView span={span} />}
      {(span.kind === "goal" || span.kind === "result" || span.kind === "guard") && <TextView span={span} />}
    </ScrollArea>
  );
}
