import { Suspense } from "react";
import { PartnerListContent } from "./components/PartnerListContent";

export default function PartnersPage() {
  return (
    <Suspense>
      <PartnerListContent />
    </Suspense>
  );
}
