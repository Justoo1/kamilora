import { Suspense } from "react";

import { SchedulerContent } from "../components/SchedulerContent";

export default function FacilitySchedulerPage() {
  // SchedulerContent reads reservation_id/task_id via useSearchParams, which
  // App Router requires inside a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <SchedulerContent />
    </Suspense>
  );
}
