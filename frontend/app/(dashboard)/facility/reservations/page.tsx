import { Suspense } from "react";

import { ReservationListContent } from "../components/ReservationListContent";

export default function ReservationsPage() {
  return (
    <Suspense>
      <ReservationListContent />
    </Suspense>
  );
}
