import { Suspense } from "react";
import { TestSystemDetailContent } from "../../components/TestSystemDetailContent";

export default async function TestSystemDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense>
      <TestSystemDetailContent id={id} />
    </Suspense>
  );
}
