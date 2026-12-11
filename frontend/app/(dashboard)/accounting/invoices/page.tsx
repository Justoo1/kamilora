import { InvoiceListContent } from "../components/InvoiceListContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function InvoicesPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <InvoiceListContent moveType="out_invoice" />
    </PermissionGate>
  );
}
