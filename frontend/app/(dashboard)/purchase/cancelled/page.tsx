import { PurchaseListContent } from "../components/PurchaseListContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function CancelledPurchaseOrdersPage() {
  return (
    <PermissionGate appId="purchase" action="read" fallback={<AccessDenied />}>
      <PurchaseListContent
        title="Cancelled Orders"
        emptyTitle="No cancelled orders"
        emptyHint="Cancelled purchase orders appear here."
        states={["cancel"]}
        allowDelete={false}
      />
    </PermissionGate>
  );
}
