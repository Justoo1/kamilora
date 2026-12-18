import type { Metadata } from "next";

import { PayLinkPage } from "@/components/pay/PayLinkPage";

// The address carries a secret: keep it out of search engines and referrers.
export const metadata: Metadata = {
  title: "Pay school fees",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function Page() {
  return <PayLinkPage />;
}
