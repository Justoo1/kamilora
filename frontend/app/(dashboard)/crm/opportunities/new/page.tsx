import { Suspense } from "react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { OpportunityForm } from "../../components/OpportunityForm";

export default function NewOpportunityPage() {
  return (
    <PermissionGate
      appId="crm"
      action="create"
      fallback={<AccessDenied message="Creating opportunities needs CRM create access." />}
    >
      <Suspense>
        <OpportunityForm mode="create" />
      </Suspense>
    </PermissionGate>
  );
}
