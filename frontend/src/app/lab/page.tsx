import { Suspense } from "react";
import { Lab } from "@/components/stage/lab";

export default function LabPage() {
  return (
    <Suspense fallback={null}>
      <Lab />
    </Suspense>
  );
}
