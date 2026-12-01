"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { Float } from "@react-three/drei";
import { useMemo, useRef } from "react";
import * as THREE from "three";

/** Decorative 3D agent network: nodes on a sphere linked to their nearest neighbours. */
function Network() {
  const group = useRef<THREE.Group>(null);
  const { points, lines } = useMemo(() => {
    const n = 28;
    const pts: THREE.Vector3[] = [];
    for (let i = 0; i < n; i++) {
      const phi = Math.acos(1 - (2 * (i + 0.5)) / n);
      const theta = Math.PI * (1 + Math.sqrt(5)) * i;
      pts.push(
        new THREE.Vector3(
          Math.cos(theta) * Math.sin(phi),
          Math.sin(theta) * Math.sin(phi),
          Math.cos(phi),
        ).multiplyScalar(1.6),
      );
    }
    const verts: number[] = [];
    pts.forEach((a, i) =>
      pts.forEach((b, j) => {
        if (j > i && a.distanceTo(b) < 1.15) verts.push(a.x, a.y, a.z, b.x, b.y, b.z);
      }),
    );
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(verts, 3));
    return { points: pts, lines: geo };
  }, []);

  useFrame((_, dt) => {
    if (group.current) {
      group.current.rotation.y += dt * 0.18;
      group.current.rotation.x += dt * 0.05;
    }
  });

  return (
    <group ref={group}>
      <lineSegments geometry={lines}>
        <lineBasicMaterial color="#8b5cf6" transparent opacity={0.35} />
      </lineSegments>
      {points.map((p, i) => (
        <mesh key={i} position={p}>
          <sphereGeometry args={[i % 7 === 0 ? 0.09 : 0.05, 16, 16]} />
          <meshBasicMaterial color={i % 7 === 0 ? "#22d3ee" : "#c4b5fd"} />
        </mesh>
      ))}
    </group>
  );
}

export default function HeroScene() {
  return (
    <Canvas camera={{ position: [0, 0, 5], fov: 45 }} dpr={[1, 1.5]} aria-hidden>
      <Float speed={1.2} floatIntensity={0.6}>
        <Network />
      </Float>
    </Canvas>
  );
}
