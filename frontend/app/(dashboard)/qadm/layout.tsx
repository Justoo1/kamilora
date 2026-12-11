export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function QadmLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="qadm">{children}</SidebarLayout>;
}
