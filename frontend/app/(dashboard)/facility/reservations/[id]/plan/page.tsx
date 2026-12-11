import { StudyPlanContent } from "../../../components/planner/StudyPlanContent";

export default async function ReservationStudyPlanPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <StudyPlanContent reservationId={id} />;
}
