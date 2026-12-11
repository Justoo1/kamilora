import { PartnerDetailContent } from "../components/PartnerDetailContent";

export default async function PartnerDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <PartnerDetailContent partnerId={id} />;
}
