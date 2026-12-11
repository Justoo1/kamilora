import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ReportsIndex } from "../components/ReportsIndex";

export default function CrmReportsPage() {
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <ReportsIndex />
    </PermissionGate>
  );
}
