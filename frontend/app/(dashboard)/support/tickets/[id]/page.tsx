import { TicketDetailContent } from "../components/TicketDetailContent";

export default async function SupportTicketDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <TicketDetailContent ticketId={id} />;
}
