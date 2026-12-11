import { NewPurchaseOrderContent } from "../components/NewPurchaseOrderContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function NewPurchaseOrderPage() {
  return (
    <PermissionGate appId="purchase" action="create" fallback={<AccessDenied />}>
      <NewPurchaseOrderContent />
    </PermissionGate>
  );
}
