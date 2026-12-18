import { Suspense } from "react";
import { PaymentReturn } from "@/components/portal/family/PaymentReturn";

export default function Page() {
  // useSearchParams needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <PaymentReturn />
    </Suspense>
  );
}
