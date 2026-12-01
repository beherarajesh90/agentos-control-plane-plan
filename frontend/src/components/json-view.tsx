"use client";

import { useState } from "react";
import { Check, ChevronRight, Copy } from "lucide-react";

type Json = string | number | boolean | null | Json[] | { [k: string]: Json };

function Scalar({ value }: { value: Exclude<Json, Json[] | { [k: string]: Json }> }) {
  const [open, setOpen] = useState(false);
  if (value === null) return <span className="text-zinc-500">null</span>;
  if (typeof value === "number") return <span className="text-amber-300 tabular-nums">{value}</span>;
  if (typeof value === "boolean") return <span className="text-fuchsia-300">{String(value)}</span>;
  const long = value.length > 160 || value.includes("\n");
  const shown = !long || open ? value : value.slice(0, 160).replace(/\n/g, "↵") + "…";
  return (
    <span className="text-emerald-300 break-words whitespace-pre-wrap">
      “{shown}”
      {long && (
        <button onClick={() => setOpen(!open)} className="ml-1.5 text-[10px] text-zinc-500 underline hover:text-zinc-300">
          {open ? "less" : "more"}
        </button>
      )}
    </span>
  );
}

function Node({ name, value, depth, defaultOpen }: { name?: string; value: Json; depth: number; defaultOpen: boolean }) {
  const isArr = Array.isArray(value);
  const isObj = value !== null && typeof value === "object";
  const [open, setOpen] = useState(defaultOpen && depth < 3);
  const label = name !== undefined && <span className="text-sky-300">{name}<span className="text-zinc-600">: </span></span>;
  if (!isObj) return <div className="pl-4">{label}<Scalar value={value as never} /></div>;
  const entries = isArr ? (value as Json[]).map((v, i) => [String(i), v] as const) : Object.entries(value as object);
  const [o, c] = isArr ? ["[", "]"] : ["{", "}"];
  if (entries.length === 0) return <div className="pl-4">{label}<span className="text-zinc-500">{o}{c}</span></div>;
  return (
    <div className="pl-4">
      <button onClick={() => setOpen(!open)} className="group -ml-4 flex items-start gap-0.5 text-left">
        <ChevronRight className={`mt-0.5 size-3 shrink-0 text-zinc-600 transition-transform group-hover:text-zinc-300 ${open ? "rotate-90" : ""}`} />
        <span>{label}<span className="text-zinc-500">{o}</span>{!open && <span className="text-zinc-600"> {entries.length} {isArr ? "items" : "keys"} </span>}{!open && <span className="text-zinc-500">{c}</span>}</span>
      </button>
      {open && (
        <>
          {entries.map(([k, v]) => <Node key={k} name={isArr ? undefined : k} value={v as Json} depth={depth + 1} defaultOpen={defaultOpen} />)}
          <div className="text-zinc-500">{c}</div>
        </>
      )}
    </div>
  );
}

/** Collapsible, copyable JSON for request and response bodies. */
export function JsonView({ value, defaultOpen = true, maxHeight = "28rem" }: { value: unknown; defaultOpen?: boolean; maxHeight?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(JSON.stringify(value, null, 2));
    setCopied(true);
    setTimeout(() => setCopied(false), 1200);
  };
  return (
    <div className="group/json relative rounded-md border border-zinc-800 bg-zinc-950/80">
      <button onClick={copy} aria-label="Copy JSON"
        className="absolute right-2 top-2 z-10 rounded p-1 text-zinc-500 opacity-0 transition-opacity hover:text-zinc-100 focus-visible:opacity-100 group-hover/json:opacity-100">
        {copied ? <Check className="size-3.5 text-emerald-400" /> : <Copy className="size-3.5" />}
      </button>
      <div className="overflow-auto p-3 font-mono text-[11.5px] leading-[1.55]" style={{ maxHeight }}>
        <Node value={value as Json} depth={0} defaultOpen={defaultOpen} />
      </div>
    </div>
  );
}
