import { CapaDetailContent } from "../../components/CapaDetailContent";

export default async function CapaDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <CapaDetailContent capaId={id} />;
}
