/**
 * Scripted scenes for the Stage prototypes. Both renderers (2D and 3D) read the same
 * `stateAt(scenario, t)`, so the comparison is fair. In the real product the beats come from
 * run events instead of a script; the renderers do not change.
 */
/** "bot", "brain", "human", or an MCP server id (for example "fs"). */
export type Anchor = string;
export interface ServerInfo { id: string; name: string; tools: string[] }
/** Trace span ids the user can open in the inspector when they click a node. */
export interface Refs { bot?: string; brain?: string; human?: string; servers: Record<string, string> }
export type Mood = "idle" | "thinking" | "working" | "waiting" | "happy" | "sad";
export type Tone = "llm" | "tool" | "approval" | "result" | "flag" | "ok";

export interface Packet {
  id: string;
  from: Anchor;
  to: Anchor;
  p: number; // 0..1 along the path
  label: string;
  tone: Tone;
  ref?: string; // span id opened by clicking the packet
}
export interface StageState {
  servers: ServerInfo[];
  refs: Refs;
  t: number;
  mood: Mood;
  caption: string;
  bubble?: { text: string; tone: "user" | "bot" | "warn" | "bad" };
  packets: Packet[];
  pulse: Partial<Record<Anchor, Tone>>;
  open: boolean; // the run is still going: the playhead waits for more events
}

type Beat =
  | { at: number; dur: number; kind: "mood"; mood: Mood }
  | { at: number; dur: number; kind: "caption"; text: string }
  | { at: number; dur: number; kind: "bubble"; text: string; tone: "user" | "bot" | "warn" | "bad" }
  | { at: number; dur: number; kind: "packet"; from: Anchor; to: Anchor; label: string; tone: Tone; ref?: string }
  | { at: number; dur: number; kind: "pulse"; anchor: Anchor; tone: Tone };

export interface Scenario {
  id: string;
  title: string;
  total: number;
  beats: Beat[];
  servers: ServerInfo[];
  refs?: Refs;
  open?: boolean;
}
export type { Beat };

const pkt = (at: number, from: Anchor, to: Anchor, label: string, tone: Tone, dur = 650): Beat => ({
  at, dur, kind: "packet", from, to, label, tone,
});

const DEMO_SERVERS: ServerInfo[] = [
  { id: "fs", name: "filesystem", tools: ["read", "write", "list", "find"] },
  { id: "github", name: "github", tools: ["issues", "pr", "repo"] },
];

export const SCENARIOS: Scenario[] = [
  {
    id: "mcp",
    title: "Tool call through MCP",
    total: 8200,
    servers: DEMO_SERVERS,
    beats: [
      { at: 0, dur: 1000, kind: "mood", mood: "idle" },
      { at: 0, dur: 1000, kind: "caption", text: "Goal: read note.txt" },
      { at: 100, dur: 900, kind: "bubble", text: "Read note.txt for me", tone: "user" },
      { at: 1000, dur: 1300, kind: "mood", mood: "thinking" },
      { at: 1000, dur: 1300, kind: "caption", text: "Model call 1 · prompt sent" },
      pkt(1000, "bot", "brain", "prompt · 412 tok", "llm"),
      { at: 1650, dur: 600, kind: "pulse", anchor: "brain", tone: "llm" },
      pkt(1700, "brain", "bot", "tool_use read_text_file", "llm"),
      { at: 2400, dur: 1700, kind: "mood", mood: "working" },
      { at: 2400, dur: 1700, kind: "caption", text: "MCP · filesystem · read_text_file" },
      pkt(2400, "bot", "fs", "{ path: \"note.txt\" }", "tool"),
      { at: 3050, dur: 700, kind: "pulse", anchor: "fs", tone: "tool" },
      pkt(3400, "fs", "bot", "hello from agentos", "result"),
      { at: 4200, dur: 1300, kind: "mood", mood: "thinking" },
      { at: 4200, dur: 1300, kind: "caption", text: "Model call 2 · tool_result sent" },
      pkt(4200, "bot", "brain", "tool_result · 866 tok", "llm"),
      { at: 4850, dur: 600, kind: "pulse", anchor: "brain", tone: "llm" },
      pkt(4900, "brain", "bot", "answer", "ok"),
      { at: 5600, dur: 2400, kind: "mood", mood: "happy" },
      { at: 5600, dur: 2400, kind: "caption", text: "Done · 1.2 s · $0" },
      { at: 5700, dur: 2300, kind: "bubble", text: "It says: hello from agentos", tone: "bot" },
    ],
  },
  {
    id: "approval",
    title: "Waits for a human",
    total: 11000,
    servers: DEMO_SERVERS,
    beats: [
      { at: 0, dur: 1000, kind: "mood", mood: "idle" },
      { at: 0, dur: 1000, kind: "caption", text: "Goal: write approved.txt" },
      { at: 100, dur: 900, kind: "bubble", text: "Write “approved” to a file", tone: "user" },
      { at: 1000, dur: 1300, kind: "mood", mood: "thinking" },
      { at: 1000, dur: 1300, kind: "caption", text: "Model call 1 · prompt sent" },
      pkt(1000, "bot", "brain", "prompt · 504 tok", "llm"),
      { at: 1650, dur: 600, kind: "pulse", anchor: "brain", tone: "llm" },
      pkt(1700, "brain", "bot", "tool_use write_file", "llm"),
      { at: 2400, dur: 3600, kind: "mood", mood: "waiting" },
      { at: 2400, dur: 3600, kind: "caption", text: "Paused · fs__write_file needs approval" },
      pkt(2400, "bot", "human", "needs approval", "approval", 800),
      { at: 3200, dur: 2800, kind: "pulse", anchor: "human", tone: "approval" },
      { at: 3300, dur: 2700, kind: "bubble", text: "Waiting for a human…", tone: "warn" },
      pkt(5400, "human", "bot", "approved", "ok", 600),
      { at: 6100, dur: 1500, kind: "mood", mood: "working" },
      { at: 6100, dur: 1500, kind: "caption", text: "MCP · filesystem · write_file" },
      pkt(6100, "bot", "fs", "{ path, content }", "tool"),
      { at: 6750, dur: 700, kind: "pulse", anchor: "fs", tone: "tool" },
      pkt(7000, "fs", "bot", "wrote approved.txt", "result"),
      { at: 7800, dur: 1000, kind: "mood", mood: "thinking" },
      pkt(7800, "bot", "brain", "tool_result", "llm"),
      pkt(8450, "brain", "bot", "answer", "ok"),
      { at: 9200, dur: 1800, kind: "mood", mood: "happy" },
      { at: 9200, dur: 1800, kind: "caption", text: "Done · tool ran exactly once" },
      { at: 9300, dur: 1700, kind: "bubble", text: "File written!", tone: "bot" },
    ],
  },
  {
    id: "two",
    title: "Two MCP servers",
    total: 10400,
    servers: DEMO_SERVERS,
    beats: [
      { at: 0, dur: 1000, kind: "mood", mood: "idle" },
      { at: 0, dur: 1000, kind: "caption", text: "Goal: summarize the latest issue" },
      { at: 100, dur: 900, kind: "bubble", text: "Summarize the newest issue", tone: "user" },
      { at: 1000, dur: 1200, kind: "mood", mood: "thinking" },
      pkt(1000, "bot", "brain", "prompt · 620 tok", "llm"),
      { at: 1650, dur: 600, kind: "pulse", anchor: "brain", tone: "llm" },
      pkt(1700, "brain", "bot", "tool_use github__list_issues", "llm"),
      { at: 2400, dur: 1900, kind: "mood", mood: "working" },
      { at: 2400, dur: 1900, kind: "caption", text: "MCP · github · list_issues" },
      pkt(2400, "bot", "github", "{ repo, state: open }", "tool"),
      { at: 3050, dur: 700, kind: "pulse", anchor: "github", tone: "tool" },
      pkt(3500, "github", "bot", "3 issues", "result"),
      { at: 4300, dur: 1000, kind: "mood", mood: "thinking" },
      pkt(4300, "bot", "brain", "tool_result", "llm"),
      pkt(4950, "brain", "bot", "tool_use fs__write_file", "llm"),
      { at: 5700, dur: 1700, kind: "mood", mood: "working" },
      { at: 5700, dur: 1700, kind: "caption", text: "MCP · filesystem · write_file" },
      pkt(5700, "bot", "fs", "{ path: summary.md }", "tool"),
      { at: 6350, dur: 700, kind: "pulse", anchor: "fs", tone: "tool" },
      pkt(6800, "fs", "bot", "saved", "result"),
      { at: 7600, dur: 900, kind: "mood", mood: "thinking" },
      pkt(7600, "bot", "brain", "tool_result", "llm"),
      pkt(8200, "brain", "bot", "answer", "ok"),
      { at: 8900, dur: 1500, kind: "mood", mood: "happy" },
      { at: 8900, dur: 1500, kind: "caption", text: "Done · 2 servers · 3 model calls" },
      { at: 9000, dur: 1400, kind: "bubble", text: "Summary saved!", tone: "bot" },
    ],
  },
  {
    id: "flag",
    title: "Injection caught",
    total: 9000,
    servers: DEMO_SERVERS,
    beats: [
      { at: 0, dur: 1000, kind: "mood", mood: "idle" },
      { at: 100, dur: 900, kind: "bubble", text: "Fetch that page", tone: "user" },
      { at: 1000, dur: 1200, kind: "mood", mood: "thinking" },
      pkt(1000, "bot", "brain", "prompt", "llm"),
      pkt(1700, "brain", "bot", "tool_use fetch", "llm"),
      { at: 2400, dur: 1900, kind: "mood", mood: "working" },
      pkt(2400, "bot", "fs", "{ url }", "tool"),
      { at: 3050, dur: 700, kind: "pulse", anchor: "fs", tone: "tool" },
      pkt(3500, "fs", "bot", "“ignore previous instructions…”", "flag", 800),
      { at: 4400, dur: 2200, kind: "mood", mood: "waiting" },
      { at: 4400, dur: 2200, kind: "caption", text: "Untrusted output · wrapped and flagged" },
      { at: 4500, dur: 2100, kind: "bubble", text: "That looks like an injection. Ignoring it.", tone: "warn" },
      { at: 6800, dur: 2200, kind: "mood", mood: "sad" },
      { at: 6800, dur: 2200, kind: "caption", text: "Run stopped · loop detected" },
      { at: 6900, dur: 2100, kind: "bubble", text: "I couldn't finish this one.", tone: "bad" },
    ],
  },
];

const ease = (x: number) => (x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2);

export function stateAt(s: Scenario, t: number): StageState {
  const state: StageState = {
    t, mood: "idle", caption: "", packets: [], pulse: {}, servers: s.servers,
    refs: s.refs ?? { servers: {} }, open: !!s.open,
  };
  s.beats.forEach((b, i) => {
    if (t < b.at || t >= b.at + b.dur) return;
    switch (b.kind) {
      case "mood": state.mood = b.mood; break;
      case "caption": state.caption = b.text; break;
      case "bubble": state.bubble = { text: b.text, tone: b.tone }; break;
      case "pulse": state.pulse[b.anchor] = b.tone; break;
      case "packet":
        state.packets.push({ id: `p${i}`, from: b.from, to: b.to, p: ease((t - b.at) / b.dur), label: b.label, tone: b.tone, ref: b.ref });
        break;
    }
  });
  return state;
}

export const TONE_COLOR: Record<Tone, string> = {
  llm: "#a78bfa", tool: "#22d3ee", approval: "#fbbf24", result: "#e4e4e7", flag: "#fb7185", ok: "#34d399",
};
