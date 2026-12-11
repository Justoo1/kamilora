import { Suspense } from "react";
import { ExportsContent } from "../components/ExportsContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function DocumentExportsPage() {
  return (
    <PermissionGate appId="document_management" action="read" fallback={<AccessDenied />}>
      {/* useSearchParams needs a boundary for the static shell. */}
      <Suspense fallback={null}>
        <ExportsContent />
      </Suspense>
    </PermissionGate>
  );
}
