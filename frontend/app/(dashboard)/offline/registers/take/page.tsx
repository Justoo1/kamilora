import { Suspense } from "react";

import { OfflineGate } from "@/components/offline/OfflineGate";
import { OfflineTakeRegister } from "@/components/offline/registers/OfflineTakeRegister";

export default function OfflineTakeRegisterPage() {
  return (
    <OfflineGate>
      <Suspense>
        <OfflineTakeRegister />
      </Suspense>
    </OfflineGate>
  );
}
