import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineTakeLesson } from "@/components/offline/registers/OfflineTakeLesson";

export default function OfflineTakeLessonPage() {
  return (
    <OfflineGate>
      <Suspense>
        <OfflineTakeLesson />
      </Suspense>
    </OfflineGate>
  );
}
