import { Suspense } from "react";
import { TestSystemListContent } from "../components/TestSystemListContent";

export default function TestSystemsPage() {
  return (
    <Suspense>
      <TestSystemListContent />
    </Suspense>
  );
}
