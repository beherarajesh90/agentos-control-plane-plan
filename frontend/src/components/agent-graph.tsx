"use client";

import "@xyflow/react/dist/style.css";
import { Background, Controls, Position, ReactFlow, type Edge, type Node } from "@xyflow/react";
import { useMemo } from "react";
import type { AgentEvent } from "@/lib/api";

const base = "rounded-lg border px-3 py-2 text-xs font-medium shadow-lg";
const ends = { sourcePosition: Position.Right, targetPosition: Position.Left };

/** Derives the agent/LLM/tool graph from events. The log is the single source of truth. */
function build(events: AgentEvent[], live: boolean) {
  const nodes: Node[] = [];
  const edges: Edge[] = [];
  const agent = events.find((e) => e.type === "RunStarted")?.agent_id;
  if (!agent) return { nodes, edges };
  const failed = events.some((e) => e.type === "RunFailed");
  const done = events.some((e) => e.type === "RunCompleted");
  const status = failed ? "failed" : done ? "done" : live ? "working" : "idle";
  const color = { failed: "#f43f5e", done: "#10b981", working: "#8b5cf6", idle: "#71717a" }[status];

  nodes.push({
    id: "agent",
    position: { x: 0, y: 120 },
    data: { label: `${agent} · ${status}` },
    style: { borderColor: color, boxShadow: `0 0 24px ${color}55`, background: "#18181b", color: "#fafafa" },
    className: base,
    ...ends,
  });
  nodes.push({
    id: "llm",
    position: { x: 280, y: 0 },
    data: { label: `LLM · ${events.filter((e) => e.type === "LLMCalled").length} calls` },
    style: { background: "#18181b", color: "#fafafa", borderColor: "#3f3f46" },
    className: base,
    ...ends,
  });
  edges.push({ id: "agent-llm", source: "agent", target: "llm", animated: live });

  const called = events.filter((e) => e.type === "ToolCalled");
  const tools = [...new Set(called.map((e) => e.payload.call.name as string))];
  tools.forEach((name, i) => {
    const n = called.filter((e) => e.payload.call.name === name).length;
    nodes.push({
      id: `tool-${name}`,
      position: { x: 280, y: 120 + i * 80 },
      data: { label: `${name} · ${n}×` },
      style: { background: "#18181b", color: "#67e8f9", borderColor: "#155e75" },
      className: base,
      ...ends,
    });
    edges.push({ id: `agent-${name}`, source: "agent", target: `tool-${name}`, animated: live });
  });
  return { nodes, edges };
}

export function AgentGraph({ events, live }: { events: AgentEvent[]; live: boolean }) {
  const { nodes, edges } = useMemo(() => build(events, live), [events, live]);
  if (!nodes.length)
    return <div className="grid h-full place-items-center text-sm text-zinc-500">Select or start a run</div>;
  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      fitView
      proOptions={{ hideAttribution: true }}
      nodesDraggable={false}
      nodesConnectable={false}
    >
      <Background gap={24} color="#27272a" />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}
