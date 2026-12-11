// All school pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function SchoolLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="school">{children}</SidebarLayout>;
}
