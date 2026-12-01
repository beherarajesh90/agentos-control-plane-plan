"use client";

import { useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plug, Trash2 } from "lucide-react";
import {
  addServer, adminToken, deleteSecret, listSecrets, listServers, putSecret, removeServer,
} from "@/lib/admin-api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

function errorText(e: unknown) {
  return e instanceof Error ? e.message : "failed";
}

function TokenGate({ onSet }: { onSet: () => void }) {
  const [value, setValue] = useState("");
  return (
    <Card className="max-w-md">
      <CardHeader><CardTitle>Admin token</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-zinc-400">
          Connections can start local processes and store secrets, so they need the API&apos;s ADMIN_TOKEN.
          It is kept in this tab only.
        </p>
        <Input type="password" value={value} onChange={(e) => setValue(e.target.value)} placeholder="ADMIN_TOKEN" />
        <Button onClick={() => { adminToken.set(value); onSet(); }} disabled={!value}>Unlock</Button>
      </CardContent>
    </Card>
  );
}

function Servers() {
  const qc = useQueryClient();
  const servers = useQuery({ queryKey: ["servers"], queryFn: listServers, retry: false });
  const [name, setName] = useState("");
  const [command, setCommand] = useState("");
  const [args, setArgs] = useState("");
  const add = useMutation({
    mutationFn: () =>
      addServer({ name, transport: "stdio", command, args: args.split(/\s+/).filter(Boolean), env: {} }),
    onSuccess: () => { setName(""); setCommand(""); setArgs(""); qc.invalidateQueries({ queryKey: ["servers"] }); },
  });
  const remove = useMutation({
    mutationFn: removeServer,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["servers"] }),
  });

  return (
    <Card>
      <CardHeader><CardTitle className="flex items-center gap-2"><Plug className="size-4" /> MCP servers</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        {servers.isError && <p className="text-sm text-rose-400">{errorText(servers.error)}</p>}
        <ul className="space-y-2">
          {Object.entries(servers.data ?? {}).map(([n, tools]) => (
            <li key={n} className="rounded-lg border border-zinc-800 p-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-sm">{n}</span>
                <Button size="icon" variant="ghost" aria-label={`Remove ${n}`} onClick={() => remove.mutate(n)}>
                  <Trash2 className="size-4" />
                </Button>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {tools.map((t) => <Badge key={t} variant="secondary" className="font-mono">{t.split("__")[1]}</Badge>)}
              </div>
            </li>
          ))}
          {servers.data && Object.keys(servers.data).length === 0 && (
            <li className="text-sm text-zinc-500">No servers connected.</li>
          )}
        </ul>
        <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <div className="grid gap-1.5"><Label htmlFor="srv-name">Name</Label>
            <Input id="srv-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="fs" /></div>
          <div className="grid gap-1.5"><Label htmlFor="srv-cmd">Command</Label>
            <Input id="srv-cmd" value={command} onChange={(e) => setCommand(e.target.value)} placeholder="npx.cmd" /></div>
          <div className="grid gap-1.5"><Label htmlFor="srv-args">Arguments</Label>
            <Input id="srv-args" value={args} onChange={(e) => setArgs(e.target.value)}
              placeholder="-y @modelcontextprotocol/server-filesystem C:/data" /></div>
          {add.isError && <p className="text-sm text-rose-400">{errorText(add.error)}</p>}
          <Button type="submit" disabled={!name || !command || add.isPending}>
            {add.isPending ? "Connecting…" : "Connect server"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Secrets() {
  const qc = useQueryClient();
  const secrets = useQuery({ queryKey: ["secrets"], queryFn: listSecrets, retry: false });
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const save = useMutation({
    mutationFn: () => putSecret(name, value),
    onSuccess: () => { setName(""); setValue(""); qc.invalidateQueries({ queryKey: ["secrets"] }); },
  });
  const del = useMutation({
    mutationFn: deleteSecret,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["secrets"] }),
  });

  return (
    <Card>
      <CardHeader><CardTitle className="flex items-center gap-2"><KeyRound className="size-4" /> Secrets</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-zinc-400">
          Encrypted at rest. Values are write-only; reference them in server env as{" "}
          <code className="font-mono text-xs">{"${secret:NAME}"}</code>.
        </p>
        <ul className="space-y-1">
          {(secrets.data ?? []).map((s) => (
            <li key={s} className="flex items-center justify-between rounded-md border border-zinc-800 px-3 py-1.5">
              <span className="font-mono text-sm">{s}</span>
              <Button size="icon" variant="ghost" aria-label={`Delete ${s}`} onClick={() => del.mutate(s)}>
                <Trash2 className="size-4" />
              </Button>
            </li>
          ))}
        </ul>
        <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <div className="grid gap-1.5"><Label htmlFor="sec-name">Name</Label>
            <Input id="sec-name" value={name} onChange={(e) => setName(e.target.value.toUpperCase())} placeholder="GITHUB_TOKEN" /></div>
          <div className="grid gap-1.5"><Label htmlFor="sec-val">Value</Label>
            <Input id="sec-val" type="password" value={value} onChange={(e) => setValue(e.target.value)} /></div>
          {save.isError && <p className="text-sm text-rose-400">{errorText(save.error)}</p>}
          <Button type="submit" disabled={!name || !value || save.isPending}>Save secret</Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function Connections() {
  const [unlockedAt, setUnlockedAt] = useState(0); // bumped to re-read the token after unlock/lock
  const unlocked = useSyncExternalStore(
    () => () => {},
    () => (unlockedAt >= 0 ? adminToken.get() !== "" : false),
    () => false,
  );
  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold">Connections</h2>
          <p className="text-sm text-zinc-400">Plug external services into agents through MCP.</p>
        </div>
        {unlocked && (
          <Button variant="outline" size="sm" onClick={() => { adminToken.clear(); setUnlockedAt((n) => n + 1); }}>Lock</Button>
        )}
      </div>
      {unlocked ? (
        <div className="grid gap-6 md:grid-cols-2"><Servers /><Secrets /></div>
      ) : (
        <TokenGate onSet={() => setUnlockedAt((n) => n + 1)} />
      )}
    </div>
  );
}
