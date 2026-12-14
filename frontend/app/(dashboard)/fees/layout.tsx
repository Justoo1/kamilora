// All fees pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function FeesLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="fees">{children}</SidebarLayout>;
}
