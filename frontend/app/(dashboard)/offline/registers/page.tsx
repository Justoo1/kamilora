import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineRegisters } from "@/components/offline/registers/OfflineRegisters";

export default function OfflineRegistersPage() {
  return (
    <OfflineGate>
      <Suspense>
        <OfflineRegisters />
      </Suspense>
    </OfflineGate>
  );
}
