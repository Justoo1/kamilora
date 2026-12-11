import { QuotationsContent } from "../components/QuotationsContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function QuotationsPage() {
  return (
    <PermissionGate appId="sales" action="read" fallback={<AccessDenied />}>
      <QuotationsContent />
    </PermissionGate>
  );
}
