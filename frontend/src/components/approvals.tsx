"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, Check, Clock, ShieldAlert, X } from "lucide-react";
import {
  adminToken, ApiError, decideApproval, listApprovals, type PendingApproval,
} from "@/lib/admin-api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

function useCountdown(expiresAt: string) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const s = Math.max(0, Math.floor((new Date(expiresAt).getTime() - now) / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return { expired: s === 0, label: h > 0 ? `${h}h ${m}m` : m > 0 ? `${m}m ${s % 60}s` : `${s}s` };
}

function ApprovalCard({ item }: { item: PendingApproval }) {
  const qc = useQueryClient();
  const original = JSON.stringify(item.arguments, null, 2);
  const [text, setText] = useState(original);
  const [reason, setReason] = useState("");
  const { expired, label } = useCountdown(item.expires_at);

  let parsed: Record<string, unknown> | null = null;
  try {
    parsed = JSON.parse(text);
  } catch {
    parsed = null;
  }
  const edited = parsed !== null && text !== original;

  const done = () => qc.invalidateQueries({ queryKey: ["approvals"] });
  const decide = useMutation({
    mutationFn: (d: "approve" | "reject") =>
      decideApproval(item.approval_id, d, d === "approve"
        ? (edited && parsed ? { arguments: parsed } : {})
        : { reason: reason || undefined }),
    onSuccess: (r) => { toast.success(`Request ${r.status}`); done(); },
    onError: (e) => {
      // 409 (decided elsewhere / run ended) and 410 (expired) mean the card is stale.
      if (e instanceof ApiError && (e.status === 409 || e.status === 410)) done();
      toast.error(e instanceof Error ? e.message : "failed");
    },
  });

  return (
    <Card className="border-amber-900/40">
      <CardHeader className="pb-2">
        <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-base">
          <span className="flex items-center gap-2 font-mono">
            <ShieldAlert className="size-4 text-amber-400" /> {item.tool}
          </span>
          <span className={`flex items-center gap-1 text-xs ${expired ? "text-rose-400" : "text-zinc-400"}`}>
            <Clock className="size-3.5" /> {expired ? "expired" : `expires in ${label}`}
          </span>
        </CardTitle>
        <p className="text-xs text-zinc-500">
          agent <span className="text-zinc-300">{item.agent ?? "?"}</span> · run{" "}
          <span className="font-mono text-zinc-300">{item.root_run_id}</span> · policy{" "}
          {item.policy.rule ? `rule “${item.policy.rule}”` : item.policy.source}
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {item.recent_flags.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 rounded-md border border-rose-900/50 bg-rose-950/30 p-2 text-xs text-rose-300">
            <AlertTriangle className="size-4" /> Suspicious content seen earlier in this run:
            {item.recent_flags.map((f) => <Badge key={f} variant="destructive">{f}</Badge>)}
          </div>
        )}
        <div>
          <label htmlFor={`args-${item.approval_id}`} className="mb-1 block text-xs font-medium text-zinc-400">
            Arguments {edited && <span className="text-amber-400">(edited)</span>}
          </label>
          <Textarea id={`args-${item.approval_id}`} value={text} onChange={(e) => setText(e.target.value)}
            rows={Math.min(10, text.split("\n").length + 1)} className="font-mono text-xs" spellCheck={false} />
          {parsed === null && <p className="mt-1 text-xs text-rose-400">Not valid JSON</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={decide.isPending || parsed === null || expired}
            onClick={() => decide.mutate("approve")}>
            <Check className="size-4" /> {edited ? "Edit & approve" : "Approve"}
          </Button>
          <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (optional)"
            className="h-8 max-w-56 text-xs" aria-label="Rejection reason" />
          <Button size="sm" variant="destructive" disabled={decide.isPending} onClick={() => decide.mutate("reject")}>
            <X className="size-4" /> Reject
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

export function Approvals() {
  const hasToken = useSyncExternalStore(() => () => {}, () => adminToken.get() !== "", () => false);
  const q = useQuery({
    queryKey: ["approvals"], queryFn: listApprovals, refetchInterval: 3000, retry: false, enabled: hasToken,
  });
  const seen = useRef<Set<string> | null>(null); // null until the first load, so we do not toast it
  useEffect(() => {
    if (!q.data) return;
    const fresh = q.data.filter((a) => !seen.current?.has(a.approval_id));
    if (seen.current && fresh.length)
      toast.warning(`${fresh.length} new approval request${fresh.length > 1 ? "s" : ""}`);
    seen.current = new Set(q.data.map((a) => a.approval_id));
  }, [q.data]);

  if (!hasToken)
    return <p className="p-6 text-sm text-zinc-400">Unlock the admin token on the Connections page first.</p>;
  return (
    <div className="mx-auto w-full max-w-3xl space-y-4 p-6">
      <div>
        <h2 className="text-lg font-semibold">Approvals</h2>
        <p className="text-sm text-zinc-400">Tool calls waiting for a human decision. Runs are paused, not running.</p>
      </div>
      {q.isError && <p className="text-sm text-rose-400">{(q.error as Error).message}</p>}
      {q.data?.length === 0 && <p className="rounded-lg border border-zinc-800 p-6 text-center text-sm text-zinc-500">Nothing is waiting.</p>}
      {q.data?.map((a) => <ApprovalCard key={a.approval_id} item={a} />)}
    </div>
  );
}
