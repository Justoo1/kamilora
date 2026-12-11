import { SaleOrderDetailContent } from "../components/SaleOrderDetailContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function SaleOrderDetailPage() {
  return (
    <PermissionGate appId="sales" action="read" fallback={<AccessDenied />}>
      <SaleOrderDetailContent />
    </PermissionGate>
  );
}
