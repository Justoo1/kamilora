import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ReportView } from "../../components/ReportView";

export default async function CrmReportPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <ReportView reportKey={key} />
    </PermissionGate>
  );
}
