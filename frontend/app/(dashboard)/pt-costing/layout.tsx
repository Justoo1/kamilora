// All pt-costing pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function PtCostingLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="pt-costing">{children}</SidebarLayout>;
}
