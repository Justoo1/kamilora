import { Suspense } from "react";
import { ConsultantListContent } from "./components/ConsultantListContent";

export default function ConsultantManagementPage() {
  return (
    <Suspense>
      <ConsultantListContent />
    </Suspense>
  );
}
