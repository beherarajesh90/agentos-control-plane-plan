import { Connections } from "@/components/connections";
import { SiteHeader } from "@/components/site-header";

export default function ConnectionsPage() {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <SiteHeader />
      <Connections />
    </div>
  );
}
