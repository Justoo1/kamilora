import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineStudents } from "@/components/offline/school/OfflineStudents";

export default function OfflineStudentsPage() {
  return (
    <OfflineGate>
      <Suspense>
        <OfflineStudents />
      </Suspense>
    </OfflineGate>
  );
}
