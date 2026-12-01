"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { adminToken, listApprovals } from "@/lib/admin-api";
import { Badge } from "@/components/ui/badge";

const LINKS = [
  { href: "/", label: "Dashboard" },
  { href: "/approvals", label: "Approvals" },
  { href: "/audit", label: "Audit" },
  { href: "/connections", label: "Connections" },
];

/** Shared top bar. The Approvals link shows how many requests are waiting. */
export function SiteHeader() {
  const path = usePathname();
  const hasToken = useSyncExternalStore(() => () => {}, () => adminToken.get() !== "", () => false);
  const pending = useQuery({
    queryKey: ["approvals"], queryFn: listApprovals, refetchInterval: 5000, retry: false, enabled: hasToken,
  });
  const n = pending.data?.length ?? 0;
  return (
    <header className="flex items-center gap-6 border-b border-zinc-800 px-6 py-4">
      <Link href="/" className="text-xl font-semibold tracking-tight">AgentOS</Link>
      <nav className="flex items-center gap-4 text-sm text-zinc-400">
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href}
            className={`flex items-center gap-1.5 hover:text-zinc-100 ${path === l.href ? "text-zinc-100" : ""}`}>
            {l.label}
            {l.href === "/approvals" && n > 0 && <Badge variant="destructive" className="px-1.5">{n}</Badge>}
          </Link>
        ))}
      </nav>
    </header>
  );
}
