import { AuditTypeDetailContent } from "../../../components/AuditTypeDetailContent";

export default async function AuditTypeDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <AuditTypeDetailContent auditTypeId={id} />;
}
