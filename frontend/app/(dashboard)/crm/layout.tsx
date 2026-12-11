export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function CRMLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="crm">{children}</SidebarLayout>;
}
