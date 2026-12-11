import { Suspense } from "react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PipelineBoard } from "../components/PipelineBoard";

/** My Pipeline: the board, or the list with `?view=list` (decision 37). */
export default function OpportunitiesPage() {
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <Suspense>
        <PipelineBoard />
      </Suspense>
    </PermissionGate>
  );
}
