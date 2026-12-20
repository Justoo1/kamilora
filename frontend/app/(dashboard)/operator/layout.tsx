// The operator console (Phase 15) requires authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";
import { OperatorGate } from "@/components/tenants/OperatorGate";

export default function OperatorLayout({ children }: { children: React.ReactNode }) {
  return (
    <SidebarLayout appId="operator">
      <OperatorGate>{children}</OperatorGate>
    </SidebarLayout>
  );
}
