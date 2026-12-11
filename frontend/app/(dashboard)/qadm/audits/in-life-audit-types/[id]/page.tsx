import { InLifeAuditTypeDetailContent } from "../../../components/InLifeAuditTypeDetailContent";

export default async function InLifeAuditTypeDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <InLifeAuditTypeDetailContent typeId={id} />;
}
