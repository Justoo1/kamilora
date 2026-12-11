import { Suspense } from "react";
import { OverviewContent } from "./components/OverviewContent";

export default function TestManagementOverviewPage() {
  return (
    <Suspense>
      <OverviewContent />
    </Suspense>
  );
}
