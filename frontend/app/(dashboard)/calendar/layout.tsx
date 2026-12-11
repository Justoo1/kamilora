export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function CalendarLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="calendar">{children}</SidebarLayout>;
}
