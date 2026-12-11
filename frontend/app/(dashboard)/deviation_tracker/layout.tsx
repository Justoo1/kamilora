export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function DeviationTrackerLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="deviation_tracker">{children}</SidebarLayout>;
}
