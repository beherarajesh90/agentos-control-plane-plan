"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState } from "react";
import { Box, Pause, Play, RotateCcw, Square as Flat, SkipForward } from "lucide-react";
import type { AgentEvent } from "@/lib/api";
import { stateAt } from "@/lib/stage-script";
import { scenarioFromEvents } from "@/lib/stage-live";
import { Stage2D } from "@/components/stage/stage-2d";

const Stage3D = dynamic(() => import("@/components/stage/stage-3d"), {
  ssr: false,
  loading: () => <div className="grid h-full place-items-center text-sm text-zinc-500">Loading 3D…</div>,
});

type View = "2d" | "3d";

/**
 * Plays a run as a story. Live runs animate as events arrive (the playhead catches up if it
 * falls behind); finished runs replay from the start. Click any packet or node to open the
 * exact request or result in the inspector.
 */
export function LiveStage({ events, live, onSelect }: { events: AgentEvent[]; live: boolean; onSelect: (spanId: string) => void }) {
  const scenario = useMemo(() => scenarioFromEvents(events, live), [events, live]);
  const [view, setView] = useState<View>("2d");
  const [paused, setPaused] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [t, setT] = useState(0);
  const latest = useRef(scenario);
  useEffect(() => { latest.current = scenario; }, [scenario]);

  useEffect(() => {
    if (paused) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = now - last;
      last = now;
      setT((p) => {
        const total = latest.current.total;
        // A live run that is far ahead of the playhead plays faster so the bot never lags.
        const boost = live ? Math.min(3, 1 + Math.max(0, (total - p - 2500) / 2500)) : 1;
        return Math.min(p + dt * speed * boost, total);
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [paused, speed, live]);

  const state = useMemo(() => stateAt(scenario, t), [scenario, t]);
  const atEnd = t >= scenario.total - 1;

  if (events.length === 0)
    return <div className="grid h-full place-items-center text-sm text-zinc-500">Select a run, or start one, to watch the agent work.</div>;

  return (
    <div className="relative flex h-full flex-col">
      <div className="relative min-h-0 flex-1">
        {view === "2d" ? <Stage2D s={state} onSelect={onSelect} /> : <Stage3D s={state} onSelect={onSelect} />}
        <div role="tablist" aria-label="Renderer" className="absolute right-3 top-3 flex gap-0.5 rounded-lg border border-zinc-800 bg-zinc-950/90 p-0.5 text-xs backdrop-blur">
          {([["2d", "2D", Flat], ["3d", "3D", Box]] as const).map(([v, label, Icon]) => (
            <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
              className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium ${view === v ? "bg-zinc-700 text-zinc-50" : "text-zinc-400 hover:text-zinc-200"}`}>
              <Icon className="size-3.5" /> {label}
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center gap-3 border-t border-zinc-800 bg-zinc-950 px-4 py-2 text-xs">
        <button onClick={() => setPaused(!paused)} aria-label={paused ? "Play" : "Pause"}
          className="rounded p-1 text-zinc-300 hover:bg-zinc-800">{paused ? <Play className="size-4" /> : <Pause className="size-4" />}</button>
        <button onClick={() => { setT(0); setPaused(false); }} aria-label="Replay from start"
          className="rounded p-1 text-zinc-300 hover:bg-zinc-800"><RotateCcw className="size-4" /></button>
        <input type="range" min={0} max={Math.max(1, scenario.total)} value={t} aria-label="Playback position"
          onChange={(e) => { setPaused(true); setT(Number(e.target.value)); }} className="flex-1 accent-violet-400" />
        <select aria-label="Speed" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}
          className="rounded border border-zinc-700 bg-zinc-900 px-1.5 py-0.5">
          {[0.5, 1, 2, 4].map((s) => <option key={s} value={s}>{s}×</option>)}
        </select>
        <button onClick={() => { setT(scenario.total); }} className="flex items-center gap-1 rounded px-2 py-1 text-zinc-300 hover:bg-zinc-800">
          <SkipForward className="size-3.5" /> {scenario.open ? "Live" : "End"}
        </button>
        <span className="w-20 text-right font-mono tabular-nums text-zinc-500">
          {scenario.open && atEnd ? "● live" : `${(t / 1000).toFixed(1)}s`}
        </span>
      </div>
    </div>
  );
}
