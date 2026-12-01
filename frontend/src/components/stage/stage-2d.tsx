"use client";

import { motion } from "motion/react";
import { type Anchor, type Mood, type StageState, TONE_COLOR } from "@/lib/stage-script";

/* ---------- the bot (SVG) ------------------------------------------------------------------ */

const EYE = "#67e8f9";
const MOOD_LIGHT: Record<Mood, string> = {
  idle: "#a78bfa", thinking: "#a78bfa", working: "#22d3ee", waiting: "#fbbf24", happy: "#34d399", sad: "#fb7185",
};

function Eyes({ mood }: { mood: Mood }) {
  const blink = { scaleY: [1, 1, 0.08, 1], transition: { duration: 4.2, repeat: Infinity, times: [0, 0.9, 0.94, 1] } };
  const eye = (cx: number, cy: number, rx: number, ry: number, color = EYE) => (
    <motion.g style={{ transformBox: "fill-box", transformOrigin: "center" }} animate={blink}>
      <ellipse cx={cx} cy={cy} rx={rx} ry={ry} fill={color} />
      <ellipse cx={cx - rx * 0.28} cy={cy - ry * 0.35} rx={rx * 0.3} ry={ry * 0.26} fill="#fff" opacity={0.95} />
    </motion.g>
  );
  if (mood === "happy")
    return (
      <g stroke={EYE} strokeWidth={6} strokeLinecap="round" fill="none">
        <path d="M63 99 Q75 83 87 99" /><path d="M113 99 Q125 83 137 99" />
      </g>
    );
  if (mood === "sad")
    return (
      <g>
        {eye(76, 96, 9, 11, "#7dd3fc")}{eye(124, 96, 9, 11, "#7dd3fc")}
        <path d="M62 85 L88 77" stroke="#7dd3fc" strokeWidth={4} strokeLinecap="round" />
        <path d="M138 85 L112 77" stroke="#7dd3fc" strokeWidth={4} strokeLinecap="round" />
        <motion.ellipse cx={86} cy={108} rx={3.2} ry={5} fill="#7dd3fc" animate={{ cy: [108, 122], opacity: [0.9, 0] }}
          transition={{ duration: 1.6, repeat: Infinity }} />
      </g>
    );
  if (mood === "thinking")
    return (
      <motion.g animate={{ x: [3, 6, 3], y: [-5, -7, -5] }} transition={{ duration: 2.4, repeat: Infinity }}>
        {eye(76, 94, 9, 13)}{eye(124, 94, 9, 13)}
      </motion.g>
    );
  if (mood === "working")
    return (
      <g>
        {eye(76, 95, 10, 9, "#22d3ee")}{eye(124, 95, 10, 9, "#22d3ee")}
        <path d="M64 79 L88 77" stroke="#22d3ee" strokeWidth={4} strokeLinecap="round" />
        <path d="M136 79 L112 77" stroke="#22d3ee" strokeWidth={4} strokeLinecap="round" />
      </g>
    );
  if (mood === "waiting")
    return <g>{eye(76, 95, 9, 13, "#fcd34d")}{eye(124, 95, 9, 13, "#fcd34d")}</g>;
  return <g>{eye(76, 95, 9, 13)}{eye(124, 95, 9, 13)}</g>;
}

function Mouth({ mood }: { mood: Mood }) {
  const p = mood === "happy" ? "M86 116 Q100 132 114 116" : mood === "sad" ? "M90 124 Q100 114 110 124"
    : mood === "waiting" ? "M92 120 L108 120" : "M91 117 Q100 124 109 117";
  return <path d={p} stroke={mood === "happy" ? "#34d399" : "#a5b4fc"} strokeWidth={4} strokeLinecap="round" fill="none" />;
}

export function Bot2D({ mood }: { mood: Mood }) {
  const light = MOOD_LIGHT[mood];
  const armUp = mood === "happy" ? -150 : mood === "working" ? -70 : mood === "waiting" ? -95 : 0;
  const spring = { type: "spring" as const, stiffness: 120, damping: 12 };
  return (
    <svg viewBox="0 0 200 244" width="220" height="268" aria-label={`Agent bot, ${mood}`}>
      <defs>
        <linearGradient id="head" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#d9d6f5" />
        </linearGradient>
        <linearGradient id="body" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f1effc" /><stop offset="1" stopColor="#c7c2ec" />
        </linearGradient>
        <radialGradient id="screen" cx="0.5" cy="0.3" r="0.9">
          <stop offset="0" stopColor="#2a2150" /><stop offset="1" stopColor="#120d26" />
        </radialGradient>
        <filter id="glow" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="4" /></filter>
      </defs>

      <motion.ellipse cx={100} cy={236} rx={46} ry={7} fill="#000" opacity={0.4}
        animate={{ rx: [46, 40, 46], opacity: [0.4, 0.28, 0.4] }} transition={{ duration: 2.6, repeat: Infinity, ease: "easeInOut" }} />

      <motion.g animate={{ y: [0, -7, 0] }} transition={{ duration: 2.6, repeat: Infinity, ease: "easeInOut" }}>
        {/* feet */}
        <ellipse cx={76} cy={220} rx={19} ry={10} fill="#c4b5fd" /><ellipse cx={124} cy={220} rx={19} ry={10} fill="#c4b5fd" />
        {/* arms (behind body) */}
        <motion.g style={{ transformOrigin: "62px 172px" }} animate={{ rotate: mood === "idle" || mood === "thinking" ? [4, -4, 4] : -armUp * 0.35 }} transition={mood === "idle" || mood === "thinking" ? { duration: 3, repeat: Infinity } : spring}>
          <rect x={44} y={166} width={22} height={44} rx={11} fill="url(#body)" /><circle cx={55} cy={208} r={9} fill="#c4b5fd" />
        </motion.g>
        <motion.g style={{ transformOrigin: "138px 172px" }} animate={{ rotate: mood === "idle" || mood === "thinking" ? [-4, 4, -4] : armUp * 0.55 }} transition={mood === "idle" || mood === "thinking" ? { duration: 3, repeat: Infinity } : spring}>
          <rect x={134} y={166} width={22} height={44} rx={11} fill="url(#body)" /><circle cx={145} cy={208} r={9} fill="#c4b5fd" />
        </motion.g>
        {/* body */}
        <rect x={60} y={152} width={80} height={64} rx={32} fill="url(#body)" />
        <circle cx={100} cy={184} r={13} fill="#120d26" />
        <motion.circle cx={100} cy={184} r={7} fill={light} animate={{ opacity: [1, 0.45, 1] }} transition={{ duration: 1.6, repeat: Infinity }} />
        {/* head */}
        <circle cx={17} cy={96} r={13} fill="#c4b5fd" /><circle cx={183} cy={96} r={13} fill="#c4b5fd" />
        <circle cx={17} cy={96} r={6} fill="#8b5cf6" /><circle cx={183} cy={96} r={6} fill="#8b5cf6" />
        <rect x={22} y={34} width={156} height={124} rx={58} fill="url(#head)" />
        <ellipse cx={58} cy={52} rx={26} ry={9} fill="#fff" opacity={0.75} transform="rotate(-18 58 52)" />
        <rect x={38} y={54} width={124} height={88} rx={38} fill="url(#screen)" stroke="#3b2f63" strokeWidth={2} />
        <Eyes mood={mood} />
        <ellipse cx={55} cy={120} rx={10} ry={5.5} fill="#f9a8d4" opacity={0.55} />
        <ellipse cx={145} cy={120} rx={10} ry={5.5} fill="#f9a8d4" opacity={0.55} />
        <Mouth mood={mood} />
        {/* antenna */}
        <motion.g style={{ transformOrigin: "100px 36px" }} animate={{ rotate: [-6, 6, -6] }} transition={{ duration: 2.2, repeat: Infinity, ease: "easeInOut" }}>
          <rect x={97} y={14} width={6} height={24} rx={3} fill="#a78bfa" />
          <motion.circle cx={100} cy={11} r={11} fill={light} filter="url(#glow)" animate={{ opacity: [0.9, 0.35, 0.9] }} transition={{ duration: mood === "thinking" ? 0.7 : 1.8, repeat: Infinity }} />
          <circle cx={100} cy={11} r={8} fill={light} /><circle cx={97} cy={8} r={2.6} fill="#fff" opacity={0.9} />
        </motion.g>
      </motion.g>
    </svg>
  );
}

/* ---------- the stage ---------------------------------------------------------------------- */

const W = 960, H = 560;
const POS = {
  bot: { x: 280, y: 330 }, brain: { x: 560, y: 92 }, human: { x: 280, y: 508 },
};
/** MCP servers stack in a column on the right; any number of them fits. */
function posOf(a: Anchor, ids: string[]) {
  if (a === "bot" || a === "brain" || a === "human") return POS[a];
  const i = Math.max(0, ids.indexOf(a)), n = Math.max(1, ids.length);
  return { x: 810, y: n === 1 ? 320 : 170 + (i * 300) / (n - 1) };
}

function curve(a: Anchor, b: Anchor, ids: string[]) {
  const A = posOf(a, ids), B = posOf(b, ids);
  const mx = (A.x + B.x) / 2, my = (A.y + B.y) / 2;
  const dx = B.x - A.x, dy = B.y - A.y;
  const n = Math.hypot(dx, dy) || 1;
  const bend = (a === "bot" ? 1 : -1) * 38;
  return { A, B, C: { x: mx - (dy / n) * bend, y: my + (dx / n) * bend } };
}
const at = (a: Anchor, b: Anchor, p: number, ids: string[]) => {
  const { A, B, C } = curve(a, b, ids);
  const q = 1 - p;
  return { x: q * q * A.x + 2 * q * p * C.x + p * p * B.x, y: q * q * A.y + 2 * q * p * C.y + p * p * B.y };
};

function Server({ x, y, name, tools, on, onClick }: { x: number; y: number; name: string; tools: string[]; on: boolean; onClick?: () => void }) {
  return (
    <g onClick={onClick} style={{ cursor: onClick ? "pointer" : undefined }} transform={`translate(${x - 82} ${y - 56})`}>
      <motion.rect width={164} height={112} rx={18} fill="#18181b" stroke={on ? "#22d3ee" : "#3f3f46"} strokeWidth={2}
        animate={{ filter: on ? "drop-shadow(0 0 14px rgba(34,211,238,.55))" : "drop-shadow(0 0 0 rgba(0,0,0,0))" }} />
      <rect x={14} y={14} width={136} height={20} rx={8} fill="#09090b" />
      {[0, 1, 2, 3].map((i) => (
        <motion.circle key={i} cx={28 + i * 16} cy={24} r={4} fill={on ? "#22d3ee" : "#52525b"}
          animate={on ? { opacity: [1, 0.2, 1] } : { opacity: 1 }} transition={{ duration: 0.6, repeat: Infinity, delay: i * 0.1 }} />
      ))}
      <text x={82} y={62} textAnchor="middle" fill="#e4e4e7" fontSize={15} fontWeight={600} fontFamily="var(--font-geist-mono)">{name}</text>
      <text x={82} y={80} textAnchor="middle" fill="#71717a" fontSize={11} fontFamily="var(--font-geist-mono)">MCP server</text>
      {tools.map((t, i) => (
        <g key={t} transform={`translate(${14 + i * 46} 92)`}>
          <rect width={42} height={12} rx={6} fill={on ? "#164e63" : "#27272a"} />
          <text x={21} y={9.5} textAnchor="middle" fill="#a5f3fc" fontSize={7.5} fontFamily="var(--font-geist-mono)">{t}</text>
        </g>
      ))}
    </g>
  );
}

export function Stage2D({ s, onSelect }: { s: StageState; onSelect?: (spanId: string) => void }) {
  const botBubble = s.bubble;
  const ids = s.servers.map((x) => x.id);
  const pick = (ref?: string) => (ref && onSelect ? () => onSelect(ref) : undefined);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-full w-full" role="img" aria-label="Agent stage">
      <defs>
        <radialGradient id="brainG" cx="0.4" cy="0.35" r="0.8"><stop offset="0" stopColor="#c4b5fd" /><stop offset="1" stopColor="#5b21b6" /></radialGradient>
        <filter id="pglow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="5" /></filter>
        <pattern id="dots" width="26" height="26" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.1" fill="#27272a" /></pattern>
      </defs>
      <rect width={W} height={H} fill="url(#dots)" />

      {/* links */}
      {(["brain", "human", ...ids] as Anchor[]).map((a) => {
        const { A, B, C } = curve("bot", a, ids);
        return <path key={a} d={`M${A.x} ${A.y} Q${C.x} ${C.y} ${B.x} ${B.y}`} stroke="#3f3f46" strokeWidth={1.5} strokeDasharray="4 7" fill="none" />;
      })}

      {/* brain / model */}
      <g transform={`translate(${POS.brain.x} ${POS.brain.y})`} onClick={pick(s.refs.brain)} style={{ cursor: s.refs.brain ? "pointer" : undefined }}>
        <motion.circle r={60} fill="#8b5cf6" filter="url(#pglow)" animate={{ opacity: s.pulse.brain ? 0.55 : 0.12 }} />
        <motion.g animate={{ scale: s.pulse.brain ? 1.1 : 1 }} transition={{ type: "spring", stiffness: 200, damping: 14 }}>
          <circle r={44} fill="url(#brainG)" stroke="#ddd6fe" strokeWidth={2} />
          <path d="M-18 6 q-6 -22 10 -22 q8 -10 18 0 q16 0 10 22 q-4 18 -18 14 q-14 4 -20 -14z" fill="none" stroke="#ede9fe" strokeWidth={3} strokeLinejoin="round" />
          <path d="M0 -14 V16 M-12 -2 H12" stroke="#ede9fe" strokeWidth={2.5} strokeLinecap="round" />
        </motion.g>
        <text y={72} textAnchor="middle" fill="#a1a1aa" fontSize={12} fontFamily="var(--font-geist-mono)">LLM · openrouter/free</text>
      </g>

      {s.servers.map((sv) => {
        const { x, y } = posOf(sv.id, ids);
        return <Server key={sv.id} x={x} y={y} name={sv.name} tools={sv.tools.length ? sv.tools : ["tools"]} on={!!s.pulse[sv.id]} onClick={pick(s.refs.servers[sv.id])} />;
      })}

      {/* human reviewer */}
      <g transform={`translate(${POS.human.x} ${POS.human.y})`} onClick={pick(s.refs.human)} style={{ cursor: s.refs.human ? "pointer" : undefined }}>
        <motion.ellipse rx={130} ry={42} fill="#f59e0b" filter="url(#pglow)" animate={{ opacity: s.pulse.human ? 0.4 : 0.06 }} />
        <rect x={-96} y={-26} width={192} height={52} rx={22} fill="#18181b" stroke={s.pulse.human ? "#f59e0b" : "#3f3f46"} strokeWidth={2} />
        <path d="M-52 -8 l14 -6 l14 6 v10 q0 12 -14 18 q-14 -6 -14 -18z" fill="#f59e0b" opacity={0.9} />
        <path d="M-45 2 l5 5 l9 -11" stroke="#18181b" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" fill="none" />
        <text x={-4} y={-2} fill="#e4e4e7" fontSize={14} fontWeight={600} fontFamily="var(--font-geist-mono)">Human reviewer</text>
        <text x={-4} y={14} fill="#71717a" fontSize={11} fontFamily="var(--font-geist-mono)">approves risky tools</text>
      </g>

      {/* bot */}
      <g transform={`translate(${POS.bot.x - 118} ${POS.bot.y - 150}) scale(1.08)`} onClick={pick(s.refs.bot)} style={{ cursor: s.refs.bot ? "pointer" : undefined }}>
        <foreignObject width={220} height={270} style={{ overflow: "visible" }}>
          <Bot2D mood={s.mood} />
        </foreignObject>
      </g>
      {s.mood === "thinking" && (
        <g>{[0, 1, 2].map((i) => (
          <motion.circle key={i} cx={POS.bot.x + 82 + i * 14} cy={POS.bot.y - 120 - i * 14} r={4 + i * 2.2} fill="#c4b5fd"
            animate={{ opacity: [0.2, 1, 0.2] }} transition={{ duration: 1.1, repeat: Infinity, delay: i * 0.18 }} />
        ))}</g>
      )}
      {s.mood === "waiting" && (
        <motion.text x={POS.bot.x + 88} y={POS.bot.y - 110} fontSize={44} fontWeight={700} fill="#fbbf24"
          animate={{ y: [POS.bot.y - 110, POS.bot.y - 122, POS.bot.y - 110] }} transition={{ duration: 1.2, repeat: Infinity }}>?</motion.text>
      )}

      {/* speech bubble */}
      {botBubble && (
        <motion.g key={botBubble.text} initial={{ opacity: 0, y: 8, scale: 0.9 }} animate={{ opacity: 1, y: 0, scale: 1 }} style={{ transformOrigin: `${POS.bot.x}px ${POS.bot.y - 150}px` }}>
          <rect x={POS.bot.x - 150} y={POS.bot.y - 218} width={300} height={44} rx={22}
            fill={botBubble.tone === "user" ? "#0c4a6e" : botBubble.tone === "warn" ? "#78350f" : botBubble.tone === "bad" ? "#7f1d1d" : "#064e3b"}
            stroke={botBubble.tone === "user" ? "#38bdf8" : botBubble.tone === "warn" ? "#fbbf24" : botBubble.tone === "bad" ? "#fb7185" : "#34d399"} />
          <path d={`M${POS.bot.x - 12} ${POS.bot.y - 174} l12 14 l12 -14z`} fill={botBubble.tone === "user" ? "#0c4a6e" : botBubble.tone === "warn" ? "#78350f" : botBubble.tone === "bad" ? "#7f1d1d" : "#064e3b"} />
          <text x={POS.bot.x} y={POS.bot.y - 190} textAnchor="middle" fill="#fafafa" fontSize={15} fontFamily="var(--font-geist-sans)">{botBubble.text}</text>
        </motion.g>
      )}

      {/* packets */}
      {s.packets.map((p) => {
        const { x, y } = at(p.from, p.to, p.p, ids);
        const c = TONE_COLOR[p.tone];
        return (
          <g key={p.id} onClick={pick(p.ref)} style={{ cursor: p.ref ? "pointer" : undefined }}>
            {[1, 2, 3].map((k) => {
              const t = at(p.from, p.to, Math.max(0, p.p - k * 0.05), ids);
              return <circle key={k} cx={t.x} cy={t.y} r={9 - k * 2} fill={c} opacity={0.35 - k * 0.08} />;
            })}
            <circle cx={x} cy={y} r={15} fill={c} opacity={0.3} filter="url(#pglow)" />
            <circle cx={x} cy={y} r={9} fill={c} stroke="#fff" strokeWidth={1.5} />
            <g transform={`translate(${x} ${y - 24})`}>
              <rect x={-p.label.length * 3.6 - 8} y={-11} width={p.label.length * 7.2 + 16} height={20} rx={10} fill="#09090b" stroke={c} />
              <text textAnchor="middle" y={3} fill="#fafafa" fontSize={11} fontFamily="var(--font-geist-mono)">{p.label}</text>
            </g>
          </g>
        );
      })}

      {/* caption */}
      <g transform={`translate(24 56)`}>
        <circle cx={6} cy={-4} r={4} fill={MOOD_LIGHT[s.mood]} />
        <text x={20} fill="#a1a1aa" fontSize={14} fontFamily="var(--font-geist-mono)">{s.caption || "idle"}</text>
      </g>
    </svg>
  );
}
