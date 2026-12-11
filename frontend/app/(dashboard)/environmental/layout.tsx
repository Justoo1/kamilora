export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function EnvironmentalLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <SidebarLayout appId="environmental">{children}</SidebarLayout>;
}
