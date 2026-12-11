import { ReservationDetailContent } from "../../components/ReservationDetailContent";

export default async function ReservationDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ReservationDetailContent reservationId={id} />;
}
