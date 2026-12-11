// Accounting pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";
import { AccountingShell } from "./components/AccountingShell";

export default function AccountingLayout({ children }: { children: React.ReactNode }) {
  return (
    <SidebarLayout appId="accounting">
      <AccountingShell>{children}</AccountingShell>
    </SidebarLayout>
  );
}
