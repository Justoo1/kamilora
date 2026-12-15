// All website builder pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function WebsiteLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="website">{children}</SidebarLayout>;
}
