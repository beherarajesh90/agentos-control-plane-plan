"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import { SCENARIOS, stateAt } from "@/lib/stage-script";
import { useStageClock } from "@/components/stage/use-stage-clock";
import { Stage2D } from "@/components/stage/stage-2d";
import { Button } from "@/components/ui/button";

const Stage3D = dynamic(() => import("@/components/stage/stage-3d"), {
  ssr: false,
  loading: () => <div className="grid h-full place-items-center text-sm text-zinc-500">Loading 3D…</div>,
});

type View = "2d" | "3d" | "both";

export function Lab() {
  const q = useSearchParams();
  const [view, setView] = useState<View>((q.get("view") as View) ?? "both");
  const [sid, setSid] = useState(q.get("scenario") ?? SCENARIOS[0].id);
  const [paused, setPaused] = useState(q.get("paused") === "1");
  const [speed, setSpeed] = useState(1);
  const scenario = SCENARIOS.find((s) => s.id === sid) ?? SCENARIOS[0];
  const [t, setT] = useStageClock(scenario.total, { paused, speed, start: Number(q.get("t") ?? 0) });
  const state = useMemo(() => stateAt(scenario, t), [scenario, t]);

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-100">
      <header className="flex flex-wrap items-center gap-3 border-b border-zinc-800 px-5 py-3">
        <h1 className="text-lg font-semibold">Stage lab</h1>
        <span className="text-sm text-zinc-500">Same scripted run drives both renderers. Pick the one you like.</span>
        <div className="ml-auto flex flex-wrap items-center gap-2 text-sm">
          <div role="tablist" className="flex gap-0.5 rounded-lg border border-zinc-800 bg-zinc-900 p-0.5">
            {(["2d", "3d", "both"] as View[]).map((v) => (
              <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
                className={`rounded-md px-3 py-1 font-medium uppercase ${view === v ? "bg-zinc-700 text-zinc-50" : "text-zinc-400 hover:text-zinc-200"}`}>{v}</button>
            ))}
          </div>
          <select aria-label="Scenario" value={sid} onChange={(e) => { setSid(e.target.value); setT(0); }}
            className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1.5">
            {SCENARIOS.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
          <select aria-label="Speed" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}
            className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1.5">
            {[0.5, 1, 2, 4].map((s) => <option key={s} value={s}>{s}×</option>)}
          </select>
          <Button size="sm" variant="outline" onClick={() => setPaused(!paused)}>{paused ? <Play className="size-4" /> : <Pause className="size-4" />}{paused ? "Play" : "Pause"}</Button>
          <Button size="sm" variant="ghost" onClick={() => setT(0)} aria-label="Restart"><RotateCcw className="size-4" /></Button>
        </div>
      </header>
      <div className={`grid min-h-0 flex-1 ${view === "both" ? "grid-cols-2" : "grid-cols-1"}`}>
        {view !== "3d" && (
          <section className="relative min-h-0 border-r border-zinc-800">
            <span className="absolute left-4 top-3 z-10 rounded bg-zinc-900 px-2 py-0.5 font-mono text-xs text-zinc-400">2D · SVG + motion</span>
            <Stage2D s={state} />
          </section>
        )}
        {view !== "2d" && (
          <section className="relative min-h-0">
            <span className="absolute left-4 top-3 z-10 rounded bg-zinc-900 px-2 py-0.5 font-mono text-xs text-zinc-400">3D · three.js</span>
            <Stage3D s={state} />
          </section>
        )}
      </div>
      <footer className="flex items-center gap-3 border-t border-zinc-800 px-5 py-2">
        <input type="range" min={0} max={scenario.total} value={Math.min(t, scenario.total)} aria-label="Scrub"
          onChange={(e) => { setPaused(true); setT(Number(e.target.value)); }} className="flex-1 accent-violet-400" />
        <span className="w-24 text-right font-mono text-xs tabular-nums text-zinc-400">{(t / 1000).toFixed(1)}s / {(scenario.total / 1000).toFixed(1)}s</span>
      </footer>
    </div>
  );
}
