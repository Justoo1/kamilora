import { FindingDetailContent } from "../../../../components/FindingDetailContent";

// Findings live under their audit, so the URL (and the sidebar's "Audits"
// highlight, and the breadcrumb) carry the parent record (QADM-BUG-23).
export default async function FindingDetailPage({
  params,
}: {
  params: Promise<{ id: string; findingId: string }>;
}) {
  const { findingId } = await params;
  return <FindingDetailContent findingId={findingId} />;
}
