import { Approvals } from "@/components/approvals";
import { SiteHeader } from "@/components/site-header";

export default function ApprovalsPage() {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <SiteHeader />
      <Approvals />
    </div>
  );
}
