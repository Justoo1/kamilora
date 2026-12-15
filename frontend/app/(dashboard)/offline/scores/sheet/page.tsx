import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineScoreSheet } from "@/components/offline/scores/OfflineScoreSheet";

export default function OfflineScoreSheetPage() {
  return (
    <Suspense>
      <OfflineGate>
        <OfflineScoreSheet />
      </OfflineGate>
    </Suspense>
  );
}
