import { DocumentDetailContent } from "../../components/DocumentDetailContent";

export default async function DocumentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <DocumentDetailContent id={id} />;
}
