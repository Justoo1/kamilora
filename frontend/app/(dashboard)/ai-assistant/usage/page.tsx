import { Suspense } from "react";

import { UsageContent } from "../components/UsageContent";

export default function AiAssistantUsagePage() {
  // UsageContent keeps its filters in the URL (useSearchParams).
  return (
    <Suspense>
      <UsageContent />
    </Suspense>
  );
}
