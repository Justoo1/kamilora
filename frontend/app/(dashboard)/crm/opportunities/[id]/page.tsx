import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { OpportunityDetailContent } from "../../components/OpportunityDetailContent";

export default function OpportunityPage() {
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <OpportunityDetailContent />
    </PermissionGate>
  );
}
