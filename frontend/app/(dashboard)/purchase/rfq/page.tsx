import { PurchaseListContent } from "../components/PurchaseListContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function RFQPage() {
  return (
    <PermissionGate appId="purchase" action="read" fallback={<AccessDenied />}>
      <PurchaseListContent
        title="Request for Quotation"
        emptyTitle="No RFQs found"
        emptyHint="Create your first RFQ to get started."
        // Everything not yet confirmed or cancelled — a sent RFQ is still an RFQ.
        states={["draft", "sent"]}
        createLabel="New RFQ"
      />
    </PermissionGate>
  );
}
