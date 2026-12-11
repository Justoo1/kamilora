// All study-radar pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function StudyRadarLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="study-radar">{children}</SidebarLayout>;
}
