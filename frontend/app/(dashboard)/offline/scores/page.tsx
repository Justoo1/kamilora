import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { ScoreSheetList } from "@/components/offline/scores/ScoreSheetList";

export default function OfflineScoresPage() {
  return (
    <Suspense>
      <OfflineGate>
        <ScoreSheetList />
      </OfflineGate>
    </Suspense>
  );
}
