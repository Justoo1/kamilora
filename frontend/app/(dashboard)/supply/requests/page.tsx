import { Suspense } from "react";
import { RequestsContent } from "../components/RequestsContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function ItemRequestsPage() {
  return (
    <PermissionGate appId="supply_ordering" action="read" fallback={<AccessDenied />}>
      {/* useSearchParams needs a boundary for the static shell. */}
      <Suspense fallback={null}>
        <RequestsContent />
      </Suspense>
    </PermissionGate>
  );
}
