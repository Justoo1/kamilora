import { SaleOrdersContent } from "../components/SaleOrdersContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function SaleOrdersPage() {
  return (
    <PermissionGate appId="sales" action="read" fallback={<AccessDenied />}>
      <SaleOrdersContent />
    </PermissionGate>
  );
}
