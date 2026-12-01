"use client";

import { useEffect, useRef, useState } from "react";

/** A looping clock in milliseconds. `fixed` pins it for deterministic screenshots. */
export function useStageClock(total: number, opts: { paused: boolean; speed: number; start?: number }) {
  const [t, setT] = useState(opts.start ?? 0);
  const last = useRef(0);
  const { paused, speed } = opts;
  useEffect(() => {
    if (paused) return;
    let raf = 0;
    last.current = performance.now();
    const tick = (now: number) => {
      const dt = now - last.current;
      last.current = now;
      setT((p) => {
        const n = p + dt * speed;
        return n > total + 900 ? 0 : n; // brief rest at the end, then loop
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [paused, speed, total]);
  return [t, setT] as const;
}
