import { CancelledOrdersContent } from "../components/CancelledOrdersContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function CancelledOrdersPage() {
  return (
    <PermissionGate appId="sales" action="read" fallback={<AccessDenied />}>
      <CancelledOrdersContent />
    </PermissionGate>
  );
}
