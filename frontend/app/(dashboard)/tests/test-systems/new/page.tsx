import { Suspense } from "react";
import { TestSystemFormContent } from "../../components/TestSystemFormContent";

export default function NewTestSystemPage() {
  return (
    <Suspense>
      <TestSystemFormContent />
    </Suspense>
  );
}
