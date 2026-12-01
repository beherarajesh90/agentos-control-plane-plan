"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, FilePen, FileText, Lock, Plus, Square } from "lucide-react";
import { fetchRuns, startRun } from "@/lib/api";
import {
  adminToken, cancelRun, listApprovals, listPrivateRuns, MODELS, startFileReaderRun, startFileWriterRun,
} from "@/lib/admin-api";
import { useRunStream } from "@/hooks/use-run-stream";
import { AgentGraph } from "@/components/agent-graph";
import { EventTimeline } from "@/components/event-timeline";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";

const HeroScene = dynamic(() => import("@/components/hero-scene"), { ssr: false });

export function Dashboard() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [scope, setScope] = useState<"demo" | "private">("demo");
  // Server snapshot is false so SSR and the first client render agree (no hydration mismatch).
  const hasToken = useSyncExternalStore(
    () => () => {},
    () => adminToken.get() !== "",
    () => false,
  );
  const [model, setModel] = useState<string>(MODELS[0]);
  const admin = scope === "private";

  const runs = useQuery({
    queryKey: ["runs", scope],
    queryFn: admin ? listPrivateRuns : fetchRuns,
    refetchInterval: 3000,
    retry: false,
  });
  const { events, live } = useRunStream(selected, admin);
  const approvals = useQuery({
    queryKey: ["approvals"], queryFn: listApprovals, refetchInterval: 5000, retry: false, enabled: hasToken,
  });
  const pendingCount = approvals.data?.length ?? 0;
  const awaiting = live && events.at(-1)?.type === "ApprovalRequested";

  const onStarted = ({ run_id }: { run_id: string }) => {
    setSelected(run_id);
    qc.invalidateQueries({ queryKey: ["runs", scope] });
  };
  const start = useMutation({
    mutationFn: () => (admin ? startFileReaderRun("Read note.txt and tell me what it says.", model) : startRun("What is 2 + 3?")),
    onSuccess: onStarted,
  });

  const cancel = useMutation({
    mutationFn: () => cancelRun(selected as string),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["runs", scope] }),
  });
  const startWriter = useMutation({
    mutationFn: () => startFileWriterRun("Write the word approved into a file named approved.txt, then say it is done.", model),
    onSuccess: onStarted,
  });

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-100">
      <header className="relative overflow-hidden border-b border-zinc-800">
        <div className="pointer-events-none absolute inset-y-0 right-0 w-1/2 opacity-80">
          <HeroScene />
        </div>
        <div className="relative flex items-center justify-between px-6 py-5">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">AgentOS</h1>
            <p className="text-sm text-zinc-400">Open control plane for AI agent teams</p>
          </div>
          <div className="flex items-center gap-4">
            <Link href="/approvals" className="flex items-center gap-1.5 text-sm text-zinc-400 hover:text-zinc-100">
              Approvals {pendingCount > 0 && <Badge variant="destructive" className="px-1.5">{pendingCount}</Badge>}
            </Link>
            <Link href="/audit" className="text-sm text-zinc-400 hover:text-zinc-100">Audit</Link>
            <Link href="/connections" className="text-sm text-zinc-400 hover:text-zinc-100">Connections</Link>
            {admin && (
              <select aria-label="Model" value={model} onChange={(e) => setModel(e.target.value)}
                className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1.5 text-sm">
                {MODELS.map((m) => <option key={m} value={m}>{m === "claude-haiku-5-5" ? `${m} (not yet verified live)` : m}</option>)}
              </select>
            )}
            {admin && (
              <Button variant="outline" onClick={() => startWriter.mutate()} disabled={startWriter.isPending}>
                <FilePen className="size-4" /> Run file writer
              </Button>
            )}
            <Button onClick={() => start.mutate()} disabled={start.isPending}>
              {admin ? <FileText className="size-4" /> : <Plus className="size-4" />}
              {admin ? "Run file reader" : "Start demo run"}
            </Button>
          </div>
        </div>
        {start.isError && (
          <p className="relative px-6 pb-3 text-sm text-rose-400">{(start.error as Error).message}</p>
        )}
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[260px_1fr_380px]">
        <aside className="border-r border-zinc-800">
          <div className="flex items-center justify-between px-4 py-3">
            <span className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-500">
              <Activity className="size-3.5" /> Runs
            </span>
            <div className="flex gap-1">
              <Button size="xs" variant={admin ? "ghost" : "secondary"}
                onClick={() => { setScope("demo"); setSelected(null); }}>Demo</Button>
              <Button size="xs" variant={admin ? "secondary" : "ghost"} disabled={!hasToken}
                title={hasToken ? "Private runs" : "Unlock on the Connections page first"}
                onClick={() => { setScope("private"); setSelected(null); }}>
                <Lock className="size-3" /> Private
              </Button>
            </div>
          </div>
          <ScrollArea className="h-[calc(100%-3rem)]">
            <ul className="space-y-1 px-2 pb-4">
              {runs.isError && <li className="px-2 text-xs text-rose-400">{(runs.error as Error).message}</li>}
              {runs.data?.map((r) => (
                <li key={r.run_id}>
                  <button
                    onClick={() => setSelected(r.run_id)}
                    className={`w-full rounded-md px-3 py-2 text-left font-mono text-xs transition-colors hover:bg-zinc-900 ${
                      selected === r.run_id ? "bg-zinc-900 text-violet-300" : "text-zinc-400"
                    }`}
                  >
                    {r.run_id}
                    <span className="ml-2 text-zinc-600">{r.events} ev</span>
                  </button>
                </li>
              ))}
            </ul>
          </ScrollArea>
        </aside>

        <main className="min-h-0 border-r border-zinc-800">
          <AgentGraph events={events} live={live} />
        </main>

        <section className="flex min-h-0 flex-col">
          <div className="flex items-center justify-between px-4 py-3">
            <span className="text-xs font-medium uppercase tracking-wider text-zinc-500">Timeline</span>
            {admin && selected && live && (
              <Button size="xs" variant="outline" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                <Square className="size-3" /> Cancel
              </Button>
            )}
            {selected && (
              <Badge variant={awaiting || live ? "default" : "secondary"}>
                {awaiting ? "awaiting approval" : live ? "live" : "finished"}
              </Badge>
            )}
          </div>
          <div className="min-h-0 flex-1">
            <EventTimeline events={events} />
          </div>
        </section>
      </div>
    </div>
  );
}
