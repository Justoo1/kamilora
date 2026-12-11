// All attendance pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function AttendanceLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="attendance">{children}</SidebarLayout>;
}
