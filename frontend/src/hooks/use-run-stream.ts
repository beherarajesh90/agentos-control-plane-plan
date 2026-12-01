"use client";

import { useEffect, useState } from "react";
import { API_URL, EVENT_TYPES, type AgentEvent } from "@/lib/api";
import { adminToken } from "@/lib/admin-api";

interface Stream {
  runId: string;
  events: AgentEvent[];
  closed: boolean;
}

const isTerminal = (e: AgentEvent) =>
  e.type === "RunCompleted" || e.type === "RunFailed" || e.type === "RunCancelled";

/** EventSource cannot send an Authorization header, so private runs use fetch + a stream reader. */
async function readAdminStream(
  runId: string,
  signal: AbortSignal,
  onEvent: (e: AgentEvent) => void,
  lastSeq: () => number,
): Promise<void> {
  // Reconnect with ?after_seq= until a terminal event arrives or the caller aborts.
  while (!signal.aborted) {
    try {
      const res = await fetch(`${API_URL}/admin/runs/${runId}/stream?after_seq=${lastSeq()}`, {
        headers: { Authorization: `Bearer ${adminToken.get()}` },
        signal,
      });
      if (!res.ok || !res.body) throw new Error(String(res.status));
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        let idx: number;
        while ((idx = buf.indexOf("\n\n")) >= 0) {
          const frame = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          const data = frame.split("\n").find((l) => l.startsWith("data: "));
          if (data) {
            const ev = JSON.parse(data.slice(6)) as AgentEvent;
            onEvent(ev);
            if (isTerminal(ev)) return;
          }
        }
      }
    } catch {
      if (signal.aborted) return;
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
}

/**
 * Streams a run's events: replays history, then live. Dedupes by seq.
 * Public runs use EventSource (auto-reconnect with Last-Event-ID); private runs use an
 * authenticated fetch reader that reconnects from the last seq it saw.
 */
export function useRunStream(runId: string | null, admin = false) {
  const [stream, setStream] = useState<Stream | null>(null);

  useEffect(() => {
    if (!runId) return;
    const update = (fn: (s: Stream) => Stream) =>
      setStream((prev) => fn(prev?.runId === runId ? prev : { runId, events: [], closed: false }));
    const add = (ev: AgentEvent) =>
      update((s) =>
        s.events.some((p) => p.seq === ev.seq)
          ? s
          : { ...s, events: [...s.events, ev], closed: isTerminal(ev) || s.closed },
      );

    if (admin) {
      const ctl = new AbortController();
      let last = 0;
      readAdminStream(runId, ctl.signal, (e) => { last = Math.max(last, e.seq); add(e); }, () => last)
        .finally(() => { if (!ctl.signal.aborted) update((s) => ({ ...s, closed: true })); });
      return () => ctl.abort();
    }

    const es = new EventSource(`${API_URL}/runs/${runId}/stream`);
    const onEvent = (msg: MessageEvent) => {
      const ev = JSON.parse(msg.data) as AgentEvent;
      add(ev);
      if (isTerminal(ev)) es.close();
    };
    EVENT_TYPES.forEach((t) => es.addEventListener(t, onEvent));
    es.onerror = () => {
      if (es.readyState === EventSource.CLOSED) update((s) => ({ ...s, closed: true }));
    };
    return () => es.close();
  }, [runId, admin]);

  // Ignore state that belongs to a previously selected run.
  const current = stream && stream.runId === runId ? stream : null;
  return { events: current?.events ?? [], live: runId !== null && !current?.closed };
}
