export const dynamic = "force-dynamic";

import { PaymentListContent } from "../components/PaymentListContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function PaymentsPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <PaymentListContent />
    </PermissionGate>
  );
}
