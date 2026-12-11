import { InvoiceDetailContent } from "../../components/InvoiceDetailContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function BillDetailPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <InvoiceDetailContent moveType="in_invoice" />
    </PermissionGate>
  );
}
