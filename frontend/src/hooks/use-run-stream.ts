"use client";

import { useEffect, useState } from "react";
import { API_URL, EVENT_TYPES, type AgentEvent } from "@/lib/api";

interface Stream {
  runId: string;
  events: AgentEvent[];
  closed: boolean;
}

/**
 * Streams a run's events over SSE: replays history, then live. Dedupes by seq.
 * EventSource reconnects on its own and sends Last-Event-ID, so the server resumes
 * from the last seq we saw; we only give up when the browser reports CLOSED.
 */
export function useRunStream(runId: string | null) {
  const [stream, setStream] = useState<Stream | null>(null);

  useEffect(() => {
    if (!runId) return;
    const es = new EventSource(`${API_URL}/runs/${runId}/stream`);
    const update = (fn: (s: Stream) => Stream) =>
      setStream((prev) => fn(prev?.runId === runId ? prev : { runId, events: [], closed: false }));
    const onEvent = (msg: MessageEvent) => {
      const ev = JSON.parse(msg.data) as AgentEvent;
      const terminal = ev.type === "RunCompleted" || ev.type === "RunFailed";
      update((s) =>
        s.events.some((p) => p.seq === ev.seq)
          ? s
          : { ...s, events: [...s.events, ev], closed: terminal || s.closed },
      );
      if (terminal) es.close();
    };
    EVENT_TYPES.forEach((t) => es.addEventListener(t, onEvent));
    es.onerror = () => {
      if (es.readyState === EventSource.CLOSED) update((s) => ({ ...s, closed: true }));
    };
    return () => es.close();
  }, [runId]);

  // Ignore state that belongs to a previously selected run.
  const current = stream && stream.runId === runId ? stream : null;
  return { events: current?.events ?? [], live: runId !== null && !current?.closed };
}
