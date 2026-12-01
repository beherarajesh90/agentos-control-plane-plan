"use client";

import "@xyflow/react/dist/style.css";
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, MiniMap, Panel, Position, ReactFlow,
  ReactFlowProvider, useReactFlow, useViewport, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import { memo, useEffect, useMemo, useRef } from "react";
import {
  CheckCircle2, ChevronLeft, ChevronRight, Cpu, Flag, Loader2, OctagonAlert, ShieldCheck, ShieldQuestion,
  ShieldX, Target, Wrench, XCircle, type LucideIcon,
} from "lucide-react";
import { fmtCost, fmtMs, type EdgeKind, type Span, type SpanKind, type SpanStatus, type Trace } from "@/lib/trace";

const COL_W = 284;
const CARD_W = 252;
const CARD_H = 104;
const STACK_H = 124;
const LANE_PAD = 16;
const LABEL_X = -196;

const KIND: Record<SpanKind, { icon: LucideIcon; chip: string; ring: string; map: string }> = {
  goal: { icon: Flag, chip: "bg-zinc-800 text-zinc-300", ring: "border-zinc-700", map: "#71717a" },
  llm: { icon: Cpu, chip: "bg-violet-500/15 text-violet-300", ring: "border-violet-500/40", map: "#8b5cf6" },
  tool: { icon: Wrench, chip: "bg-cyan-500/15 text-cyan-300", ring: "border-cyan-500/35", map: "#22d3ee" },
  approval: { icon: ShieldQuestion, chip: "bg-amber-500/15 text-amber-300", ring: "border-amber-500/40", map: "#f59e0b" },
  result: { icon: Target, chip: "bg-emerald-500/15 text-emerald-300", ring: "border-emerald-500/40", map: "#10b981" },
  guard: { icon: OctagonAlert, chip: "bg-rose-500/15 text-rose-300", ring: "border-rose-500/40", map: "#f43f5e" },
};

const EDGE: Record<EdgeKind, { color: string; label: string }> = {
  request: { color: "#a78bfa", label: "prompt" },
  call: { color: "#22d3ee", label: "tool_use" },
  approval: { color: "#f59e0b", label: "needs approval" },
  return: { color: "#71717a", label: "tool_result" },
  result: { color: "#34d399", label: "final" },
};

function StatusIcon({ s, kind }: { s: SpanStatus; kind: SpanKind }) {
  if (s === "running") return <Loader2 className="size-3.5 animate-spin text-violet-300" aria-label="running" />;
  if (s === "waiting") return <ShieldQuestion className="size-3.5 animate-pulse text-amber-300" aria-label="waiting for a human" />;
  if (s === "error") return <XCircle className="size-3.5 text-rose-400" aria-label="error" />;
  if (s === "rejected") return <ShieldX className="size-3.5 text-rose-400" aria-label="rejected" />;
  if (s === "cancelled") return <XCircle className="size-3.5 text-zinc-500" aria-label="cancelled" />;
  return kind === "approval"
    ? <ShieldCheck className="size-3.5 text-emerald-400" aria-label="approved" />
    : <CheckCircle2 className="size-3.5 text-emerald-500/80" aria-label="ok" />;
}

interface CallData extends Record<string, unknown> {
  span: Span;
  selected: boolean;
}

const CallNode = memo(function CallNode({ data }: NodeProps<Node<CallData>>) {
  const { span: s, selected } = data;
  const K = KIND[s.kind];
  const Icon = K.icon;
  const live = s.status === "running" || s.status === "waiting";
  const bad = s.status === "error" || s.status === "rejected";
  // Semantic zoom: zoomed far out the card keeps only what you can still read (name, status, time).
  const far = useViewport().zoom < 0.6;
  if (far)
    return (
      <div
        className={`trace-node flex w-[252px] flex-col justify-between rounded-lg border bg-zinc-900 px-3 py-2
          ${selected ? "border-violet-400" : bad ? "border-rose-500/60" : K.ring} ${live ? "trace-live" : ""}`}
        style={{ height: CARD_H }}
      >
        <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-zinc-600" />
        <div className="flex items-center gap-2">
          <span className={`grid size-8 shrink-0 place-items-center rounded-md ${K.chip}`}><Icon className="size-5" /></span>
          <span className="min-w-0 flex-1 truncate font-mono text-[22px] font-medium leading-none text-zinc-100">{s.title}</span>
          <span className="scale-150"><StatusIcon s={s.status} kind={s.kind} /></span>
        </div>
        <div className="flex gap-3 font-mono text-[17px] tabular-nums text-zinc-400">
          {s.durationMs !== undefined && <span>{fmtMs(s.durationMs)}</span>}
          {s.tokensIn !== undefined && <span>{s.tokensIn}→{s.tokensOut}</span>}
        </div>
        <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-zinc-600" />
      </div>
    );
  return (
    <div
      className={`trace-node w-[252px] rounded-lg border bg-zinc-900/95 px-3 py-2.5 shadow-[0_6px_18px_-8px_rgb(0_0_0/0.7)] transition-[border-color,box-shadow] duration-150
        ${selected ? "border-violet-400 shadow-[0_0_0_3px_rgb(139_92_246/0.28),0_6px_18px_-8px_rgb(0_0_0/0.7)]" : bad ? "border-rose-500/50" : K.ring}
        ${live ? "trace-live" : ""} hover:border-zinc-500`}
      style={{ height: CARD_H }}
    >
      <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-zinc-600" />
      <div className="flex items-start gap-2.5">
        <span className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-md ${K.chip}`}><Icon className="size-3.5" /></span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate font-mono text-[12.5px] font-medium text-zinc-100">{s.title}</span>
            <StatusIcon s={s.status} kind={s.kind} />
          </div>
          <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-zinc-400">{s.detail}</p>
        </div>
      </div>
      <div className="absolute inset-x-3 bottom-2 flex items-center gap-3 border-t border-zinc-800 pt-1.5 font-mono text-[10.5px] tabular-nums text-zinc-500">
        {s.durationMs !== undefined && <span>{fmtMs(s.durationMs)}</span>}
        {s.tokensIn !== undefined && <span>{s.tokensIn} → {s.tokensOut} tok</span>}
        {fmtCost(s.costUsd) && <span className="text-zinc-400">{fmtCost(s.costUsd)}</span>}
        {s.status === "waiting" && <span className="text-amber-300">awaiting a human</span>}
        {s.status === "running" && s.kind !== "approval" && <span className="text-violet-300">in flight</span>}
      </div>
      <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-zinc-600" />
    </div>
  );
});

interface LaneData extends Record<string, unknown> {
  name: string;
  width: number;
  height: number;
  index: number;
}

const LaneNode = memo(function LaneNode({ data }: NodeProps<Node<LaneData>>) {
  return (
    <div
      className={`pointer-events-none rounded-lg border border-zinc-800/70 ${data.index % 2 ? "bg-zinc-900/20" : "bg-zinc-900/45"}`}
      style={{ width: data.width, height: data.height }}
    >
    </div>
  );
});

const nodeTypes = { call: CallNode, lane: LaneNode };

function layout(trace: Trace, selected: string | null) {
  let y = 0;
  const laneY = new Map<string, number>();
  const nodes: Node[] = [];
  const width = trace.columns * COL_W + 120;
  trace.lanes.forEach((l, i) => {
    const h = l.stacks * STACK_H + LANE_PAD * 2;
    laneY.set(l.name, y);
    nodes.push({
      id: `lane-${l.name}`, type: "lane", position: { x: LABEL_X, y }, zIndex: -1,
      data: { name: l.name, width: width + Math.abs(LABEL_X), height: h, index: i } satisfies LaneData,
      selectable: false, draggable: false, focusable: false,
    });
    y += h + 10;
  });
  for (const s of trace.spans) {
    nodes.push({
      id: s.id, type: "call", draggable: false,
      position: { x: s.col * COL_W, y: (laneY.get(s.lane) ?? 0) + LANE_PAD + s.stack * STACK_H + (STACK_H - CARD_H) / 2 },
      data: { span: s, selected: s.id === selected } satisfies CallData,
    });
  }
  const edges: Edge[] = trace.edges.map((e) => {
    const st = EDGE[e.kind];
    return {
      id: e.id, source: e.source, target: e.target, type: "smoothstep", animated: e.active,
      label: st.label,
      labelStyle: { fill: "#a1a1aa", fontSize: 10, fontFamily: "var(--font-geist-mono)" },
      labelBgStyle: { fill: "#09090b" }, labelBgPadding: [4, 2] as [number, number], labelBgBorderRadius: 3,
      style: { stroke: st.color, strokeWidth: e.active ? 2 : 1.5, strokeDasharray: e.kind === "return" ? "5 4" : undefined, opacity: 0.9 },
      markerEnd: { type: MarkerType.ArrowClosed, color: st.color, width: 14, height: 14 },
    };
  });
  return { nodes, edges, laneY };
}

function Inner({
  trace, selected, onSelect, follow, onFollow,
}: {
  trace: Trace; selected: string | null; onSelect: (id: string | null) => void;
  follow: boolean; onFollow: (v: boolean) => void;
}) {
  const { nodes, edges, laneY } = useMemo(() => layout(trace, selected), [trace, selected]);
  const rf = useReactFlow();
  const vp = useViewport();
  const idx = trace.spans.findIndex((s) => s.id === selected);
  const last = trace.spans.length;
  const seen = useRef(0);

  // When a run is finished (or opened after the fact), show the whole trace at once.
  const wasLive = useRef(trace.live);
  useEffect(() => {
    const finished = wasLive.current && !trace.live;
    wasLive.current = trace.live;
    if (finished || (!trace.live && last > 0 && seen.current === 0)) {
      seen.current = last;
      const id = requestAnimationFrame(() => rf.fitView({ padding: 0.14, maxZoom: 1, duration: 450 }));
      return () => cancelAnimationFrame(id);
    }
  }, [trace.live, last, rf]);

  // Follow mode while live: when a new span arrives, select it and bring it into view.
  useEffect(() => {
    if (!follow || !trace.live || last === 0 || last === seen.current) return;
    seen.current = last;
    const s = trace.spans[last - 1];
    onSelect(s.id);
    const x = s.col * COL_W + CARD_W / 2;
    const y = (laneY.get(s.lane) ?? 0) + LANE_PAD + s.stack * STACK_H + CARD_H / 2;
    rf.setCenter(x, y, { zoom: Math.min(1, rf.getZoom()), duration: 400 });
  }, [follow, last, trace, laneY, onSelect, rf]);

  const go = (d: number) => {
    if (!last) return;
    const next = trace.spans[Math.min(last - 1, Math.max(0, (idx < 0 ? (d > 0 ? -1 : last) : idx) + d))];
    onFollow(false);
    onSelect(next.id);
    rf.setCenter(next.col * COL_W + CARD_W / 2, (laneY.get(next.lane) ?? 0) + LANE_PAD + next.stack * STACK_H + CARD_H / 2,
      { zoom: Math.min(1, rf.getZoom()), duration: 300 });
  };

  if (!last)
    return <div className="grid h-full place-items-center text-sm text-zinc-500">Select a run, or start one, to see its calls.</div>;
  return (
    <div className={`relative h-full outline-none ${vp.zoom < 0.6 ? "trace-far" : ""}`} tabIndex={0}
      onKeyDown={(e) => { if (e.key === "ArrowRight") { e.preventDefault(); go(1); } if (e.key === "ArrowLeft") { e.preventDefault(); go(-1); } }}>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.12, maxZoom: 1 }}
        minZoom={0.25} maxZoom={1.6} nodesDraggable={false} nodesConnectable={false} elementsSelectable
        onNodeClick={(_, n) => { if (n.type === "call") { onFollow(false); onSelect(n.id); } }}
        onPaneClick={() => onSelect(null)} proOptions={{ hideAttribution: true }} panOnScroll>
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#27272a" />
        <Controls showInteractive={false} position="bottom-right" />
        <MiniMap pannable zoomable position="bottom-right" style={{ width: 150, height: 96, marginBottom: 96, background: "#09090b", border: "1px solid #27272a" }}
          maskColor="rgb(9 9 11 / 0.72)" nodeColor={(n) => (n.type === "call" ? KIND[(n.data as CallData).span.kind].map : "transparent")} />
        <Panel position="top-left" style={{ zIndex: 5 }}>
          <div className="flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-950/90 p-1 text-xs backdrop-blur">
            <button onClick={() => go(-1)} aria-label="Previous call" className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"><ChevronLeft className="size-4" /></button>
            <span className="min-w-14 text-center font-mono tabular-nums text-zinc-300">{idx < 0 ? "–" : idx + 1} / {last}</span>
            <button onClick={() => go(1)} aria-label="Next call" className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"><ChevronRight className="size-4" /></button>
            <span className="mx-1 h-4 w-px bg-zinc-800" />
            <button onClick={() => onFollow(!follow)} aria-pressed={follow}
              className={`rounded px-2 py-1 ${follow ? "bg-violet-500/20 text-violet-200" : "text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"}`}>
              {follow ? "Following" : "Follow live"}
            </button>
          </div>
        </Panel>
        <Panel position="bottom-left">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-zinc-800 bg-zinc-950/90 px-3 py-1.5 text-[10.5px] text-zinc-400 backdrop-blur">
            {(Object.keys(EDGE) as EdgeKind[]).map((k) => (
              <span key={k} className="flex items-center gap-1.5">
                <span className="h-0.5 w-4 rounded" style={{ background: EDGE[k].color }} />{EDGE[k].label}
              </span>
            ))}
          </div>
        </Panel>
      </ReactFlow>
      {/* Lane names stay at the left edge while the canvas pans and zooms. */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
        {trace.lanes.map((l) => (
          <span key={l.name}
            className="absolute left-3 rounded bg-zinc-950/80 px-1.5 py-0.5 font-mono text-[11px] font-medium uppercase tracking-wide text-zinc-400"
            style={{ top: (laneY.get(l.name) ?? 0) * vp.zoom + vp.y + 8 }}>
            {l.name}
            {l.sub && <span className="ml-1.5 normal-case tracking-normal text-zinc-600">{l.sub}</span>}
          </span>
        ))}
      </div>
    </div>
  );
}

export function TraceCanvas(props: {
  trace: Trace; selected: string | null; onSelect: (id: string | null) => void;
  follow: boolean; onFollow: (v: boolean) => void;
}) {
  return (
    <ReactFlowProvider>
      <Inner {...props} />
    </ReactFlowProvider>
  );
}
