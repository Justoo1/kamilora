import { Suspense } from "react";
import type { Metadata } from "next";

import { PayLinkDone } from "@/components/pay/PayLinkDone";

export const metadata: Metadata = {
  title: "Payment",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function Page() {
  // useSearchParams needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <PayLinkDone />
    </Suspense>
  );
}
