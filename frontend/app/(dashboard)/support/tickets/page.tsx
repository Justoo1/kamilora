import { Suspense } from "react";

import { TicketListContent } from "./components/TicketListContent";

export default function SupportTicketsPage() {
  // useUrlFilters reads useSearchParams, which needs a Suspense boundary.
  return (
    <Suspense>
      <TicketListContent />
    </Suspense>
  );
}
