import type { AgentEvent } from "@/lib/api";
import type { Anchor, Beat, Mood, Refs, Scenario, ServerInfo, Tone } from "@/lib/stage-script";

/**
 * The director: turns a run's real events into a timed scenario the Stage can play.
 * Real timestamps are ignored on purpose. Model calls take seconds and tool calls take
 * milliseconds, so playing real time would either bore you or flash past. Each action gets
 * a readable duration instead; waits for a human are shortened but stay open-ended while
 * the run is still waiting. Exact timings live in the inspector.
 */
const PKT = 720; // one packet in flight
const OPEN = 3_600_000; // "until something else happens"

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const serverOf = (tool: string) => (tool.includes("__") ? tool.slice(0, tool.indexOf("__")) : "tools");
const short = (tool: string) => (tool.includes("__") ? tool.slice(tool.indexOf("__") + 2) : tool);

export function scenarioFromEvents(events: AgentEvent[], live: boolean): Scenario {
  const beats: Beat[] = [];
  const servers = new Map<string, ServerInfo>();
  const refs: Refs = { servers: {} };
  const toolServer = new Map<string, string>(); // tool_call_id -> server id
  const toolSpan = new Map<string, string>();
  let c = 0;
  let finished = false;
  const wait = { v: "none" as "none" | "llm" | "tool" | "human" };
  const m = { from: 0, mood: "idle" as Mood };

  const setMood = (next: Mood, at: number) => {
    if (next === m.mood && at === m.from) return;
    if (at > m.from) beats.push({ at: m.from, dur: at - m.from, kind: "mood", mood: m.mood });
    m.mood = next;
    m.from = at;
  };
  const server = (name: string, tool?: string) => {
    const sv = servers.get(name) ?? { id: name, name, tools: [] };
    if (tool && !sv.tools.includes(short(tool)) && sv.tools.length < 4) sv.tools.push(short(tool));
    servers.set(name, sv);
    return sv;
  };
  const packet = (at: number, from: Anchor, to: Anchor, label: string, tone: Tone, ref?: string, dur = PKT) =>
    beats.push({ at, dur, kind: "packet", from, to, label: clip(label, 34), tone, ref });
  const pulse = (at: number, anchor: Anchor, tone: Tone, dur = 700) =>
    beats.push({ at, dur, kind: "pulse", anchor, tone });
  const caption = (at: number, text: string, dur: number) => beats.push({ at, dur, kind: "caption", text });
  const bubble = (at: number, text: string, tone: "user" | "bot" | "warn" | "bad", dur: number) =>
    beats.push({ at, dur, kind: "bubble", text: clip(text, 52), tone });

  events.forEach((e, i) => {
    const p = e.payload;
    switch (e.type) {
      case "RunStarted": {
        refs.bot = e.event_id;
        setMood("idle", c);
        bubble(c + 80, String(p.goal), "user", 1000);
        caption(c, `Goal · ${p.agent?.name ?? "agent"}`, 1000);
        c += 1000;
        break;
      }
      case "StepStarted": {
        const next = events.slice(i + 1).find((x) => x.type === "LLMCalled");
        const tok = next ? `prompt · ${next.payload.response.usage.input_tokens} tok` : "prompt";
        const id = `llm-${e.event_id}`;
        refs.brain = id;
        setMood("thinking", c);
        caption(c, `Model call · ${events.filter((x) => x.type === "StepStarted").indexOf(e) + 1}`, PKT * 2);
        packet(c, "bot", "brain", tok, "llm", id);
        pulse(c + PKT * 0.7, "brain", "llm", 900);
        c += PKT;
        wait.v = "llm";
        break;
      }
      case "LLMCalled": {
        const r = p.response;
        const calls = (r.tool_calls ?? []) as { name: string }[];
        const id = refs.brain;
        pulse(c, "brain", "llm", 500);
        packet(c + 100, "brain", "bot", calls.length ? `tool_use ${short(calls[0].name)}` : "answer", calls.length ? "llm" : "ok", id);
        c += PKT + 150;
        wait.v = "none";
        break;
      }
      case "ApprovalRequested": {
        const id = e.event_id;
        refs.human = id;
        const dec = events.slice(i + 1).find(
          (x) => (x.type === "ApprovalGranted" || x.type === "ApprovalRejected") && x.payload.approval_id === id,
        );
        setMood("waiting", c);
        caption(c, `Paused · ${short(p.call.name)} needs approval`, dec ? 4000 : OPEN);
        packet(c, "bot", "human", "needs approval", "approval", id, 800);
        const waitMs = dec ? Math.min(4200, Math.max(1800, new Date(dec.ts).getTime() - new Date(e.ts).getTime())) : OPEN;
        pulse(c + 700, "human", "approval", dec ? waitMs : OPEN);
        bubble(c + 800, "Waiting for a human…", "warn", dec ? waitMs : OPEN);
        c += 800;
        if (!dec) wait.v = "human";
        else c += waitMs;
        break;
      }
      case "ApprovalGranted":
      case "ApprovalRejected": {
        const ok = e.type === "ApprovalGranted";
        packet(c, "human", "bot", ok ? "approved" : `rejected${p.reason ? ` · ${clip(String(p.reason), 14)}` : ""}`, ok ? "ok" : "flag", refs.human);
        c += PKT + 100;
        break;
      }
      case "ToolCalled": {
        const call = p.call as { id: string; name: string; arguments: unknown };
        const sv = server(serverOf(call.name), call.name);
        toolServer.set(call.id, sv.id);
        toolSpan.set(call.id, e.event_id);
        refs.servers[sv.id] = e.event_id;
        setMood("working", c);
        caption(c, `MCP · ${sv.name} · ${short(call.name)}`, PKT * 3);
        packet(c, "bot", sv.id, JSON.stringify(call.arguments), "tool", e.event_id);
        pulse(c + PKT * 0.7, sv.id, "tool", 900);
        c += PKT;
        wait.v = "tool";
        break;
      }
      case "ToolResult": {
        const sid = toolServer.get(p.tool_call_id);
        if (!sid) {
          // refused before it ran (rejected, denied, over the cap): the bot just reacts
          setMood("waiting", c);
          bubble(c, String(p.content).replace(/\s+/g, " "), "warn", 1500);
          c += 1500;
          break;
        }
        const flagged = Array.isArray(p.flags) && p.flags.length > 0;
        c += 350;
        packet(c, sid, "bot", String(p.content).replace(/\s+/g, " "), flagged || p.is_error ? "flag" : "result", toolSpan.get(p.tool_call_id));
        c += PKT + 100;
        wait.v = "none";
        break;
      }
      case "LoopDetected":
      case "BudgetExceeded":
        setMood("waiting", c);
        bubble(c, String(p.reason ?? e.type), "warn", 1600);
        c += 1600;
        break;
      case "RunCompleted":
        finished = true;
        refs.bot = e.event_id;
        setMood("happy", c);
        caption(c, `Done · ${p.total_tokens ?? 0} tokens`, OPEN);
        bubble(c + 80, String(p.text), "bot", OPEN);
        c += 2600;
        break;
      case "RunFailed":
      case "RunCancelled":
        finished = true;
        refs.bot = e.event_id;
        setMood("sad", c);
        caption(c, e.type === "RunFailed" ? "Run failed" : "Run cancelled", OPEN);
        bubble(c + 80, String(p.reason ?? p.by ?? "stopped"), "bad", OPEN);
        c += 2600;
        break;
    }
  });

  // Close the mood timeline. A run that is still waiting keeps its mood until the next event.
  const open = live && !finished;
  const moodFor: Mood = wait.v === "llm" ? "thinking" : wait.v === "tool" ? "working" : wait.v === "human" ? "waiting" : m.mood;
  if (open && wait.v !== "none") {
    setMood(moodFor, m.from);
    beats.push({ at: m.from, dur: OPEN, kind: "mood", mood: moodFor });
  } else {
    beats.push({ at: m.from, dur: Math.max(c - m.from, 600) + 600, kind: "mood", mood: m.mood });
  }

  return {
    id: "live", title: "Run", total: c + 400, beats, servers: [...servers.values()], refs, open,
  };
}
