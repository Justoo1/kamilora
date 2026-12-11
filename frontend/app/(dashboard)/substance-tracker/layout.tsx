// All substance-tracker pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function SubstanceTrackerLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="substance-tracker">{children}</SidebarLayout>;
}
