import { Suspense } from "react";
import { WeightImportContent } from "../components/WeightImportContent";

export default function WeightImportPage() {
  return (
    <Suspense>
      <WeightImportContent />
    </Suspense>
  );
}
