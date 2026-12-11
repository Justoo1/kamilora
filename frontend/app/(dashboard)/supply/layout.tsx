export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function SupplyOrderingLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <SidebarLayout appId="supply_ordering">{children}</SidebarLayout>;
}
