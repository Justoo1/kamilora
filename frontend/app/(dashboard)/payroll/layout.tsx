// All payroll pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

/** Payroll is a section of the Employees app: its sidebar, its launcher card. */
export default function PayrollLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="hr">{children}</SidebarLayout>;
}
