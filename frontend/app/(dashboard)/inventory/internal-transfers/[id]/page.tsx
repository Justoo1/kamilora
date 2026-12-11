import { TransferDetailContent } from "../../components/TransferDetailContent";

export default async function InternalTransferDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <TransferDetailContent transferId={id} kind="internal-transfers" />;
}
