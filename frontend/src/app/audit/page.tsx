import { Audit } from "@/components/audit";
import { SiteHeader } from "@/components/site-header";

export default function AuditPage() {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <SiteHeader />
      <Audit />
    </div>
  );
}
