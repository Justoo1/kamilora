import { Suspense } from "react";

import { WelcomePage } from "@/components/portal/family/WelcomePage";

export default function Page() {
  return (
    <Suspense>
      <WelcomePage />
    </Suspense>
  );
}
