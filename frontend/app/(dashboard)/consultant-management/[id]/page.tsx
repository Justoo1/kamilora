import { ConsultantDetailContent } from "../components/ConsultantDetailContent";

export default async function ConsultantDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ConsultantDetailContent consultantId={id} />;
}
