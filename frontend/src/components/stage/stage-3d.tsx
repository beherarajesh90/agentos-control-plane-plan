"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { ContactShadows, RoundedBox } from "@react-three/drei";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { type Anchor, type Mood, type StageState, TONE_COLOR } from "@/lib/stage-script";

const POS = { bot: [-3.0, -0.3, 0], brain: [1.1, 3.3, 0], human: [-3.0, -4.2, 0] } as const;
/** MCP servers stack in a column on the right; any number of them fits. */
function posOf(a: Anchor, ids: string[]): [number, number, number] {
  if (a === "bot" || a === "brain" || a === "human") return [...POS[a]];
  const i = Math.max(0, ids.indexOf(a)), n = Math.max(1, ids.length);
  return [4.4, n === 1 ? -0.2 : 1.8 - (i * 3.8) / (n - 1), 0];
}
const MOOD_LIGHT: Record<Mood, string> = {
  idle: "#a78bfa", thinking: "#a78bfa", working: "#22d3ee", waiting: "#fbbf24", happy: "#34d399", sad: "#fb7185",
};

/* Labels are canvas-texture sprites: no DOM roots inside the canvas, nothing external to load. */
interface LabelOpts { color?: string; border?: string | null; bg?: string | null; size?: number; weight?: number }
const labelCache = new Map<string, { tex: THREE.CanvasTexture; w: number; h: number }>();
function makeLabel(text: string, o: LabelOpts) {
  const key = `${text}|${JSON.stringify(o)}`;
  const hit = labelCache.get(key);
  if (hit) return hit;
  const { color = "#fafafa", border = "#3f3f46", bg = "#0b0b0e", size = 22, weight = 500 } = o;
  const dpr = 2, pad = bg || border ? 16 : 4;
  const font = `${weight} ${size * dpr}px ui-monospace, Consolas, "Geist Mono", monospace`;
  const m = document.createElement("canvas").getContext("2d")!;
  m.font = font;
  const w = Math.ceil(m.measureText(text).width + pad * 2 * dpr);
  const h = Math.ceil((size + pad) * 1.45 * dpr);
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const g = c.getContext("2d")!;
  if (bg || border) {
    g.beginPath(); g.roundRect(2, 2, w - 4, h - 4, h / 2);
    if (bg) { g.fillStyle = bg; g.fill(); }
    if (border) { g.strokeStyle = border; g.lineWidth = 3; g.stroke(); }
  }
  g.font = font; g.fillStyle = color; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(text, w / 2, h / 2 + 1);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const out = { tex, w: w / dpr / 112, h: h / dpr / 112 };
  labelCache.set(key, out);
  return out;
}
function Label3D({ text, position, opts = {}, opacity = 1 }: { text: string; position: [number, number, number]; opts?: LabelOpts; opacity?: number }) {
  const l = makeLabel(text || " ", opts);
  return (
    <sprite position={position} scale={[l.w, l.h, 1]} renderOrder={10}>
      <spriteMaterial map={l.tex} transparent depthTest={false} opacity={opacity} />
    </sprite>
  );
}

function pathPoint(a: Anchor, b: Anchor, p: number, ids: string[]): THREE.Vector3 {
  const A = new THREE.Vector3(...posOf(a, ids));
  const B = new THREE.Vector3(...posOf(b, ids));
  const mid = A.clone().add(B).multiplyScalar(0.5);
  const d = B.clone().sub(A);
  mid.add(new THREE.Vector3(-d.y, d.x, 0).normalize().multiplyScalar((a === "bot" ? 1 : -1) * 0.5)).add(new THREE.Vector3(0, 0, 0.6));
  const q = 1 - p;
  return A.multiplyScalar(q * q).add(mid.multiplyScalar(2 * q * p)).add(B.multiplyScalar(p * p));
}

/* ---------- the bot ------------------------------------------------------------------------ */

function Eyes({ mood }: { mood: Mood }) {
  const blink = useRef<THREE.Group>(null);
  useFrame(({ clock }) => {
    if (blink.current) blink.current.scale.y = (clock.elapsedTime % 4.2) > 4.0 ? 0.08 : 1;
  });
  const color = mood === "waiting" ? "#fcd34d" : mood === "sad" ? "#7dd3fc" : mood === "working" ? "#22d3ee" : "#67e8f9";
  const mat = <meshStandardMaterial color={color} emissive={color} emissiveIntensity={1.6} />;
  const z = 1.02;
  if (mood === "happy")
    return (
      <group position={[0, 0.1, z]}>
        {[-0.4, 0.4].map((x) => (
          <mesh key={x} position={[x, 0, 0]}>
            <torusGeometry args={[0.15, 0.04, 12, 28, Math.PI]} />{mat}
          </mesh>
        ))}
      </group>
    );
  const dy = mood === "thinking" ? 0.1 : 0;
  const dx = mood === "thinking" ? 0.1 : 0;
  const sy = mood === "working" ? 0.12 : 0.19;
  return (
    <group position={[dx, 0.1 + dy, z]}>
      <group ref={blink}>
        {[-0.4, 0.4].map((x) => (
          <group key={x} position={[x, 0, 0]}>
            <mesh scale={[0.13, sy, 0.06]}><sphereGeometry args={[1, 24, 24]} />{mat}</mesh>
            <mesh position={[-0.04, sy * 0.35, 0.06]} scale={[0.04, 0.05, 0.02]}><sphereGeometry args={[1, 12, 12]} /><meshBasicMaterial color="#fff" /></mesh>
          </group>
        ))}
      </group>
      {mood === "sad" && [-1, 1].map((s) => (
        <mesh key={s} position={[s * 0.4, 0.3, 0]} rotation={[0, 0, s * -0.35]}><boxGeometry args={[0.3, 0.05, 0.04]} />{mat}</mesh>
      ))}
      {mood === "working" && [-1, 1].map((s) => (
        <mesh key={s} position={[s * 0.4, 0.27, 0]} rotation={[0, 0, 0]}><boxGeometry args={[0.3, 0.05, 0.04]} />{mat}</mesh>
      ))}
    </group>
  );
}

function Bot3D({ mood }: { mood: Mood }) {
  const root = useRef<THREE.Group>(null);
  const armL = useRef<THREE.Group>(null);
  const armR = useRef<THREE.Group>(null);
  const antenna = useRef<THREE.Group>(null);
  const light = MOOD_LIGHT[mood];
  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    if (root.current) {
      root.current.position.y = Math.sin(t * 2.4) * 0.09;
      root.current.rotation.y = Math.sin(t * 0.8) * 0.12;
      root.current.rotation.z = Math.sin(t * 1.3) * 0.02;
    }
    const idle = mood === "idle" || mood === "thinking";
    const tl = idle ? -0.12 + Math.sin(t * 2) * 0.08 : mood === "happy" ? -2.5 : mood === "working" ? -0.35 : mood === "waiting" ? -0.2 : -0.1;
    const tr = idle ? 0.12 - Math.sin(t * 2) * 0.08 : mood === "happy" ? 2.5 : mood === "working" ? 1.7 : mood === "waiting" ? 2.2 : 0.1;
    const k = 1 - Math.pow(0.001, dt);
    if (armL.current) armL.current.rotation.z += (tl - armL.current.rotation.z) * k;
    if (armR.current) armR.current.rotation.z += (tr - armR.current.rotation.z) * k;
    if (antenna.current) antenna.current.rotation.z = Math.sin(t * 2.2) * 0.12;
  });
  const white = { color: "#f4f2ff", roughness: 0.28, metalness: 0.02, clearcoat: 0.8, clearcoatRoughness: 0.2 } as const;
  return (
    <group ref={root}>
      {/* head */}
      <mesh scale={[1.2, 0.98, 1]}><sphereGeometry args={[1, 64, 64]} /><meshPhysicalMaterial {...white} /></mesh>
      <RoundedBox args={[1.62, 1.08, 0.16]} radius={0.3} smoothness={6} position={[0, 0.02, 0.92]}>
        <meshStandardMaterial color="#17112b" roughness={0.25} metalness={0.3} />
      </RoundedBox>
      <Eyes mood={mood} />
      {[-0.66, 0.66].map((x) => (
        <mesh key={x} position={[x, -0.2, 1.02]}><circleGeometry args={[0.11, 24]} /><meshBasicMaterial color="#f9a8d4" transparent opacity={0.55} /></mesh>
      ))}
      <mesh position={[0, -0.2, 1.03]} rotation={[0, 0, mood === "happy" ? Math.PI : mood === "sad" ? 0 : Math.PI]} scale={mood === "happy" ? 1.1 : mood === "waiting" ? [1, 0.001, 1] : 0.7}>
        <torusGeometry args={[0.16, 0.028, 10, 24, Math.PI]} />
        <meshStandardMaterial color={mood === "happy" ? "#34d399" : "#a5b4fc"} emissive={mood === "happy" ? "#34d399" : "#a5b4fc"} emissiveIntensity={0.7} />
      </mesh>
      {mood === "waiting" && <mesh position={[0, -0.2, 1.03]}><boxGeometry args={[0.3, 0.05, 0.03]} /><meshBasicMaterial color="#a5b4fc" /></mesh>}
      {/* ears */}
      {[-1.28, 1.28].map((x) => (
        <group key={x} position={[x, 0, 0]}>
          <mesh scale={[0.5, 0.5, 0.5]}><sphereGeometry args={[0.5, 24, 24]} /><meshPhysicalMaterial color="#c4b5fd" roughness={0.3} clearcoat={0.6} /></mesh>
          <mesh position={[Math.sign(x) * 0.12, 0, 0]} scale={[0.5, 0.5, 0.5]}><sphereGeometry args={[0.28, 16, 16]} /><meshStandardMaterial color="#8b5cf6" emissive="#8b5cf6" emissiveIntensity={0.6} /></mesh>
        </group>
      ))}
      {/* antenna */}
      <group ref={antenna} position={[0, 0.95, 0]}>
        <mesh position={[0, 0.25, 0]}><cylinderGeometry args={[0.04, 0.04, 0.5, 12]} /><meshStandardMaterial color="#a78bfa" /></mesh>
        <mesh position={[0, 0.58, 0]}><sphereGeometry args={[0.15, 24, 24]} /><meshStandardMaterial color={light} emissive={light} emissiveIntensity={2.2} /></mesh>
        <pointLight position={[0, 0.58, 0.2]} color={light} intensity={1.4} distance={3.5} />
      </group>
      {/* body */}
      <mesh position={[0, -1.2, 0]} scale={[1, 0.9, 0.85]}><sphereGeometry args={[0.66, 40, 40]} /><meshPhysicalMaterial {...white} color="#dcd8f4" /></mesh>
      <mesh position={[0, -1.15, 0.52]}><circleGeometry args={[0.15, 24]} /><meshBasicMaterial color="#120d26" /></mesh>
      <mesh position={[0, -1.15, 0.53]}><circleGeometry args={[0.09, 24]} /><meshBasicMaterial color={light} /></mesh>
      {/* arms */}
      <group ref={armL} position={[-0.72, -0.95, 0]}>
        <mesh position={[0, -0.32, 0]}><capsuleGeometry args={[0.13, 0.4, 8, 16]} /><meshPhysicalMaterial {...white} color="#e3dff7" /></mesh>
        <mesh position={[0, -0.62, 0]}><sphereGeometry args={[0.15, 16, 16]} /><meshStandardMaterial color="#c4b5fd" /></mesh>
      </group>
      <group ref={armR} position={[0.72, -0.95, 0]}>
        <mesh position={[0, -0.32, 0]}><capsuleGeometry args={[0.13, 0.4, 8, 16]} /><meshPhysicalMaterial {...white} color="#e3dff7" /></mesh>
        <mesh position={[0, -0.62, 0]}><sphereGeometry args={[0.15, 16, 16]} /><meshStandardMaterial color="#c4b5fd" /></mesh>
      </group>
      {/* feet */}
      {[-0.34, 0.34].map((x) => (
        <mesh key={x} position={[x, -1.82, 0.05]} scale={[1.2, 0.6, 1.3]}><sphereGeometry args={[0.2, 20, 20]} /><meshStandardMaterial color="#c4b5fd" roughness={0.4} /></mesh>
      ))}
    </group>
  );
}

/* ---------- the world around it ------------------------------------------------------------ */

function Brain({ on, onClick }: { on: boolean; onClick?: () => void }) {
  const g = useRef<THREE.Group>(null);
  useFrame((_, dt) => {
    if (!g.current) return;
    g.current.rotation.y += dt * (on ? 1.6 : 0.4);
    const s = THREE.MathUtils.lerp(g.current.scale.x, on ? 1.18 : 1, 0.12);
    g.current.scale.setScalar(s);
  });
  return (
    <group position={[...POS.brain]} onClick={onClick}>
      <group ref={g}>
        <mesh><icosahedronGeometry args={[0.62, 1]} /><meshStandardMaterial color="#c4b5fd" wireframe emissive="#8b5cf6" emissiveIntensity={on ? 1.6 : 0.5} /></mesh>
        <mesh><sphereGeometry args={[0.42, 32, 32]} /><meshStandardMaterial color="#6d28d9" emissive="#7c3aed" emissiveIntensity={on ? 2.2 : 0.6} transparent opacity={0.9} /></mesh>
      </group>
      <pointLight color="#8b5cf6" intensity={on ? 3 : 0.7} distance={5} />
      <Label3D text="LLM · openrouter/free" position={[0, -1.1, 0.4]} opts={{ bg: null, border: null, color: "#a1a1aa", size: 17 }} />
    </group>
  );
}

function Server({ pos, name, tools, on, onClick }: { pos: [number, number, number]; name: string; tools: string[]; on: boolean; onClick?: () => void }) {
  const leds = useRef<THREE.Group>(null);
  useFrame(({ clock }) => {
    leds.current?.children.forEach((c, i) => {
      const m = (c as THREE.Mesh).material as THREE.MeshStandardMaterial;
      m.emissiveIntensity = on ? 1 + Math.sin(clock.elapsedTime * 14 + i) * 0.9 : 0.15;
    });
  });
  return (
    <group position={pos} onClick={onClick}>
      <RoundedBox args={[2.5, 1.5, 0.9]} radius={0.16} smoothness={5}>
        <meshStandardMaterial color="#1c1c21" roughness={0.45} metalness={0.5} emissive={on ? "#0891b2" : "#000"} emissiveIntensity={on ? 0.25 : 0} />
      </RoundedBox>
      <group ref={leds} position={[-0.85, 0.5, 0.46]}>
        {[0, 1, 2, 3].map((i) => (
          <mesh key={i} position={[i * 0.28, 0, 0]}><sphereGeometry args={[0.06, 12, 12]} /><meshStandardMaterial color="#22d3ee" emissive="#22d3ee" emissiveIntensity={0.15} /></mesh>
        ))}
      </group>
      {tools.map((t, i) => (
        <mesh key={t} position={[-0.8 + i * 0.55, -0.55, 0.47]}><boxGeometry args={[0.45, 0.14, 0.04]} /><meshStandardMaterial color={on ? "#0e7490" : "#3f3f46"} emissive={on ? "#22d3ee" : "#000"} emissiveIntensity={on ? 0.6 : 0} /></mesh>
      ))}
      {on && <pointLight color="#22d3ee" intensity={2.5} distance={4} position={[0, 0, 1.2]} />}
      <Label3D text={name} position={[0, 0.12, 0.5]} opts={{ bg: null, border: null, size: 24, weight: 700 }} />
      <Label3D text="MCP server" position={[0, -0.18, 0.5]} opts={{ bg: null, border: null, color: "#71717a", size: 16 }} />
    </group>
  );
}

function Human({ on, onClick }: { on: boolean; onClick?: () => void }) {
  const ring = useRef<THREE.Mesh>(null);
  const shield = useMemo(() => {
    const s = new THREE.Shape();
    s.moveTo(0, 0.42); s.bezierCurveTo(0.2, 0.36, 0.34, 0.34, 0.4, 0.34); s.lineTo(0.4, 0);
    s.bezierCurveTo(0.4, -0.22, 0.2, -0.38, 0, -0.5); s.bezierCurveTo(-0.2, -0.38, -0.4, -0.22, -0.4, 0);
    s.lineTo(-0.4, 0.34); s.bezierCurveTo(-0.34, 0.34, -0.2, 0.36, 0, 0.42);
    return s;
  }, []);
  useFrame(({ clock }) => { if (ring.current) ring.current.scale.setScalar(1 + (on ? Math.sin(clock.elapsedTime * 5) * 0.08 : 0)); });
  return (
    <group position={[...POS.human]} onClick={onClick}>
      <mesh position={[0, -0.45, 0]}><cylinderGeometry args={[1.25, 1.35, 0.25, 48]} /><meshStandardMaterial color="#1c1c21" roughness={0.5} metalness={0.4} /></mesh>
      <mesh ref={ring} position={[0, -0.31, 0]} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[1.1, 0.035, 12, 64]} /><meshStandardMaterial color="#f59e0b" emissive="#f59e0b" emissiveIntensity={on ? 2.2 : 0.4} /></mesh>
      <mesh position={[0, 0.05, 0]}><extrudeGeometry args={[shield, { depth: 0.12, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.03 }]} /><meshStandardMaterial color="#f59e0b" emissive="#b45309" emissiveIntensity={on ? 1.4 : 0.3} roughness={0.35} metalness={0.3} /></mesh>
      {on && <pointLight color="#f59e0b" intensity={3} distance={5} position={[0, 0.3, 1]} />}
      <Label3D text="Human reviewer" position={[0, -1.0, 0.6]} opts={{ bg: null, border: null, color: "#a1a1aa", size: 17 }} />
    </group>
  );
}

type PacketT = StageState["packets"][number];

/** A fixed pool of slots: Html labels are never unmounted while the scene runs. */
function PacketSlot({ p, ids, onSelect }: { p: PacketT | undefined; ids: string[]; onSelect?: (id: string) => void }) {
  const pos = p ? pathPoint(p.from, p.to, p.p, ids) : new THREE.Vector3(0, -50, 0);
  const c = p ? TONE_COLOR[p.tone] : "#000";
  return (
    <group visible={!!p} onClick={p?.ref && onSelect ? () => onSelect(p.ref as string) : undefined}>
      {p && [1, 2, 3, 4].map((k) => (
        <mesh key={k} position={pathPoint(p.from, p.to, Math.max(0, p.p - k * 0.04), ids)} scale={1 - k * 0.17}>
          <sphereGeometry args={[0.13, 12, 12]} /><meshBasicMaterial color={c} transparent opacity={0.4 - k * 0.07} />
        </mesh>
      ))}
      <mesh position={pos}><sphereGeometry args={[0.17, 20, 20]} /><meshStandardMaterial color={c} emissive={c} emissiveIntensity={2.4} /></mesh>
      <pointLight position={pos} color={c} intensity={1.6} distance={2.5} />
      {p && <Label3D text={p.label} position={[pos.x, pos.y + 0.45, pos.z]} opts={{ border: c, size: 19 }} />}
    </group>
  );
}

function Rig() {
  useFrame(({ camera, pointer }) => {
    camera.position.x += (pointer.x * 0.7 - camera.position.x) * 0.04;
    camera.position.y += (0.4 + pointer.y * 0.4 - camera.position.y) * 0.04;
    camera.lookAt(0.6, -0.5, 0);
  });
  return null;
}

export default function Stage3D({ s, onSelect }: { s: StageState; onSelect?: (spanId: string) => void }) {
  const ids = s.servers.map((x) => x.id);
  const pick = (ref?: string) => (ref && onSelect ? () => onSelect(ref) : undefined);
  const bubble = s.bubble;
  const tone = bubble?.tone === "warn" ? "#fbbf24" : bubble?.tone === "bad" ? "#fb7185" : bubble?.tone === "user" ? "#38bdf8" : "#34d399";
  return (
    <div className="relative h-full w-full">
      <Canvas camera={{ position: [0, 0.4, 17], fov: 40 }} dpr={[1, 2]} gl={{ antialias: true, alpha: true }}>
        <ambientLight intensity={0.9} />
        <directionalLight position={[3, 6, 6]} intensity={1.7} />
        <directionalLight position={[-5, 2, 3]} intensity={0.5} color="#a78bfa" />
        <Rig />
        <group position={[...POS.bot]} onClick={pick(s.refs.bot)}><Bot3D mood={s.mood} /></group>
        <Brain on={!!s.pulse.brain} onClick={pick(s.refs.brain)} />
        {s.servers.map((sv) => (
          <Server key={sv.id} pos={posOf(sv.id, ids)} name={sv.name} tools={sv.tools.length ? sv.tools : ["tools"]} on={!!s.pulse[sv.id]} onClick={pick(s.refs.servers[sv.id])} />
        ))}
        <Human on={!!s.pulse.human} onClick={pick(s.refs.human)} />
        {[0, 1, 2, 3].map((i) => <PacketSlot key={i} p={s.packets[i]} ids={ids} onSelect={onSelect} />)}
        <ContactShadows position={[-3.0, -2.3, 0]} opacity={0.5} scale={9} blur={2.4} far={4} color="#000" />
        {bubble && <Label3D text={bubble.text} position={[POS.bot[0], POS.bot[1] + 2.95, 0.6]} opts={{ border: tone, size: 26, weight: 500 }} />}
        {s.mood === "waiting" && <Label3D text="?" position={[POS.bot[0] + 1.7, POS.bot[1] + 1.7, 0.6]} opts={{ bg: null, border: null, color: "#fbbf24", size: 64, weight: 800 }} />}
      </Canvas>
      <div className="pointer-events-none absolute bottom-3 left-4 flex items-center gap-2 font-mono text-sm text-zinc-400">
        <span className="size-2 rounded-full" style={{ background: MOOD_LIGHT[s.mood] }} />{s.caption || "idle"}
      </div>
    </div>
  );
}
