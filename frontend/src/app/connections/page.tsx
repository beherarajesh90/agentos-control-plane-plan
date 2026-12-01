import Link from "next/link";
import { Connections } from "@/components/connections";

export default function ConnectionsPage() {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="flex items-center gap-6 border-b border-zinc-800 px-6 py-4">
        <Link href="/" className="text-xl font-semibold tracking-tight">AgentOS</Link>
        <nav className="flex gap-4 text-sm text-zinc-400">
          <Link href="/" className="hover:text-zinc-100">Dashboard</Link>
          <Link href="/connections" className="text-zinc-100">Connections</Link>
        </nav>
      </header>
      <Connections />
    </div>
  );
}
