// All maintenance pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function MaintenanceLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="maintenance">{children}</SidebarLayout>;
}
