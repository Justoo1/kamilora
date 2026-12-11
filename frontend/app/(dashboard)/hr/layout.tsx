// HR pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function HRLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="hr">{children}</SidebarLayout>;
}
