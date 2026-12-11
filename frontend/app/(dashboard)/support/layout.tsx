export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function SupportLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="support">{children}</SidebarLayout>;
}
