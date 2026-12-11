export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function PartnersLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="partners">{children}</SidebarLayout>;
}
