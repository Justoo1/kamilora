import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineStudentView } from "@/components/offline/school/OfflineStudentView";

export default function OfflineStudentViewPage() {
  return (
    <OfflineGate>
      <Suspense>
        <OfflineStudentView />
      </Suspense>
    </OfflineGate>
  );
}
