import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineClassView } from "@/components/offline/school/OfflineClassView";

export default function OfflineClassViewPage() {
  return (
    <OfflineGate>
      <Suspense>
        <OfflineClassView />
      </Suspense>
    </OfflineGate>
  );
}
