import { DocumentFormatDetailContent } from "../../components/DocumentFormatDetailContent";

export default async function DocumentFormatDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <DocumentFormatDetailContent formatId={id} />;
}
