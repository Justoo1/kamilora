import { GlpSubsectionDetailContent } from "../../../components/GlpSubsectionDetailContent";

export default async function GlpSubsectionDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <GlpSubsectionDetailContent subsectionId={id} />;
}
