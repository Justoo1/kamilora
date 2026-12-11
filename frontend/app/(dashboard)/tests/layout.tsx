// All test-management pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function TestManagementLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="test-management">{children}</SidebarLayout>;
}
