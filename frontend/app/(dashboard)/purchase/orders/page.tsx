import { PurchaseListContent } from "../components/PurchaseListContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function PurchaseOrdersPage() {
  return (
    <PermissionGate appId="purchase" action="read" fallback={<AccessDenied />}>
      <PurchaseListContent
        title="Purchase Orders"
        emptyTitle="No purchase orders found"
        emptyHint="Confirm a request for quotation to see it here."
        // Confirmed onwards. Draft and sent live on the RFQ page — listing
        // `sent` here too would show the same record in both places.
        states={["purchase", "done", "cancel"]}
        createLabel="New RFQ"
        // Only drafts are deletable, and none appear here — reset to draft first.
        allowDelete={false}
      />
    </PermissionGate>
  );
}
