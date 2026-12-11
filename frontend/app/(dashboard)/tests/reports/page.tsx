import { redirect } from "next/navigation";
import { ReportsIndex } from "../components/ReportsIndex";

export default async function ReportsPage({
  searchParams,
}: {
  searchParams: Promise<{ report?: string }>;
}) {
  // The picker's old addresses (`?report=census`) open that report's page.
  const { report } = await searchParams;
  if (report) redirect(`/tests/reports/${encodeURIComponent(report)}`);
  return <ReportsIndex />;
}
