import { Suspense } from "react";
import { DmListContent } from "../components/DmListContent";

export default function SynapseDmsPage() {
  return (
    <Suspense>
      <DmListContent />
    </Suspense>
  );
}
