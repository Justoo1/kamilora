// Procedures pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function SopTrackerLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <SidebarLayout appId="sop-tracker">{children}</SidebarLayout>;
}
