export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function ConsultantManagementLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="consultant_management">{children}</SidebarLayout>;
}
