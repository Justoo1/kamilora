import { AuditDetailContent } from "../../components/AuditDetailContent";

export default async function AuditDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <AuditDetailContent auditId={id} />;
}
