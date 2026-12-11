import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { QuotationsContent } from "@/app/(dashboard)/sales/components/QuotationsContent";

/** "My Quotations": the Sales quotation list, already narrowed to the signed-in
 *  salesperson. The same list and the same quotation page — not a copy
 *  (decision N7). */
export default function MyQuotationsPage() {
  return (
    <PermissionGate
      appId="sales"
      action="read"
      fallback={<AccessDenied message="Quotations live in the Sales app. Ask for Sales read access to see yours here." />}
    >
      <QuotationsContent initialMine />
    </PermissionGate>
  );
}
