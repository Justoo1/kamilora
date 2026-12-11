import { SaleOrderFormContent } from "../components/SaleOrderFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function NewSaleOrderPage() {
  return (
    <PermissionGate appId="sales" action="create" fallback={<AccessDenied />}>
      <SaleOrderFormContent />
    </PermissionGate>
  );
}
