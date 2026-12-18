import { Suspense } from "react";
import type { Metadata } from "next";

import { SandboxPayPage } from "@/components/pay/SandboxPayPage";

export const metadata: Metadata = {
  title: "Test payment",
  robots: { index: false, follow: false },
};

export default function Page() {
  // useSearchParams needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <SandboxPayPage />
    </Suspense>
  );
}
