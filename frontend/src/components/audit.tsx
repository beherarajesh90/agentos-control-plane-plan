"use client";

import { useState, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { adminToken, exportAuditJsonl, fetchAudit } from "@/lib/admin-api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const TYPE_TONE: Record<string, "default" | "secondary" | "destructive" | "outline"> = {
  ApprovalRequested: "outline", ApprovalGranted: "default", ApprovalRejected: "destructive",
  RunFailed: "destructive", RunCancelled: "secondary", LoopDetected: "destructive", BudgetExceeded: "destructive",
};

function brief(payload: Record<string, unknown>): string {
  const call = payload.call as { name?: string } | undefined;
  const parts: string[] = [];
  if (call?.name) parts.push(call.name);
  if (typeof payload.name === "string") parts.push(payload.name);
  if (payload.decided_by) parts.push(`by ${payload.decided_by}`);
  if (payload.reason) parts.push(String(payload.reason));
  const sum = payload.content_summary as { size: number } | undefined;
  if (sum) parts.push(`${sum.size} chars`);
  if (Array.isArray(payload.flags) && payload.flags.length) parts.push(`flags: ${payload.flags.join(",")}`);
  return parts.join(" · ");
}

export function Audit() {
  const hasToken = useSyncExternalStore(() => () => {}, () => adminToken.get() !== "", () => false);
  const [run, setRun] = useState("");
  const [applied, setApplied] = useState("");
  const q = useQuery({
    queryKey: ["audit", applied], queryFn: () => fetchAudit({ run_id: applied || undefined }),
    refetchInterval: 5000, retry: false, enabled: hasToken,
  });

  const download = async () => {
    const text = await exportAuditJsonl({ run_id: applied || undefined });
    const url = URL.createObjectURL(new Blob([text], { type: "application/x-ndjson" }));
    const a = document.createElement("a");
    a.href = url; a.download = "audit.jsonl"; a.click();
    URL.revokeObjectURL(url);
  };

  if (!hasToken)
    return <p className="p-6 text-sm text-zinc-400">Unlock the admin token on the Connections page first.</p>;
  return (
    <div className="mx-auto w-full max-w-5xl space-y-4 p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Audit log</h2>
          <p className="text-sm text-zinc-400">Tool calls, approvals and run outcomes. Tool output is summarized, never shown.</p>
        </div>
        <div className="flex items-center gap-2">
          <Input value={run} onChange={(e) => setRun(e.target.value)} placeholder="Run id (includes children)"
            className="h-8 w-60 font-mono text-xs" aria-label="Run id filter" />
          <Button size="sm" variant="secondary" onClick={() => setApplied(run.trim())}>Filter</Button>
          <Button size="sm" variant="outline" onClick={download}><Download className="size-4" /> JSONL</Button>
        </div>
      </div>
      {q.isError && <p className="text-sm text-rose-400">{(q.error as Error).message}</p>}
      <div className="overflow-x-auto rounded-lg border border-zinc-800">
        <table className="w-full text-left text-xs">
          <thead className="bg-zinc-900 text-zinc-400">
            <tr><th className="px-3 py-2">Time</th><th className="px-3 py-2">Run</th><th className="px-3 py-2">Agent</th>
              <th className="px-3 py-2">Event</th><th className="px-3 py-2">Detail</th></tr>
          </thead>
          <tbody className="divide-y divide-zinc-800">
            {q.data?.items.map((i) => (
              <tr key={i.id} className="hover:bg-zinc-900/50">
                <td className="whitespace-nowrap px-3 py-1.5 font-mono text-zinc-500">{new Date(i.ts).toLocaleTimeString()}</td>
                <td className="px-3 py-1.5 font-mono text-zinc-400">{i.run_id}</td>
                <td className="px-3 py-1.5">{i.agent ?? "-"}</td>
                <td className="px-3 py-1.5"><Badge variant={TYPE_TONE[i.type] ?? "secondary"}>{i.type}</Badge></td>
                <td className="px-3 py-1.5 text-zinc-400">{brief(i.payload)}</td>
              </tr>
            ))}
            {q.data?.items.length === 0 && <tr><td colSpan={5} className="px-3 py-6 text-center text-zinc-500">No events.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
