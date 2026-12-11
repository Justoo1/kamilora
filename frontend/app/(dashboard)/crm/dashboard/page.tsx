import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { DashboardContent } from "../components/DashboardContent";

export default function CrmDashboardPage() {
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <DashboardContent />
    </PermissionGate>
  );
}
