import { DeviationDetailContent } from "../../components/DeviationDetailContent";

export default async function DeviationDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <DeviationDetailContent deviationId={id} />;
}
