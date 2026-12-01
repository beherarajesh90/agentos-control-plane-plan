"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Plus } from "lucide-react";
import { fetchRuns, startRun } from "@/lib/api";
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
  const runs = useQuery({ queryKey: ["runs"], queryFn: fetchRuns, refetchInterval: 3000 });
  const { events, live } = useRunStream(selected);
  const start = useMutation({
    mutationFn: () => startRun("What is 2 + 3?"),
    onSuccess: ({ run_id }) => {
      setSelected(run_id);
      qc.invalidateQueries({ queryKey: ["runs"] });
    },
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
            <Link href="/connections" className="text-sm text-zinc-400 hover:text-zinc-100">Connections</Link>
            <Button onClick={() => start.mutate()} disabled={start.isPending}>
              <Plus className="size-4" /> Start demo run
            </Button>
          </div>
        </div>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[260px_1fr_380px]">
        <aside className="border-r border-zinc-800">
          <div className="flex items-center gap-2 px-4 py-3 text-xs font-medium uppercase tracking-wider text-zinc-500">
            <Activity className="size-3.5" /> Runs
          </div>
          <ScrollArea className="h-[calc(100%-2.5rem)]">
            <ul className="space-y-1 px-2 pb-4">
              {runs.isError && <li className="px-2 text-xs text-rose-400">API unreachable</li>}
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
            {selected && <Badge variant={live ? "default" : "secondary"}>{live ? "live" : "finished"}</Badge>}
          </div>
          <div className="min-h-0 flex-1">
            <EventTimeline events={events} />
          </div>
        </section>
      </div>
    </div>
  );
}
