import { DocumentFormatTypeDetailContent } from "../../../components/DocumentFormatTypeDetailContent";

export default async function DocumentFormatTypeDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <DocumentFormatTypeDetailContent formatTypeId={id} />;
}
