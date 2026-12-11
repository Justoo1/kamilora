export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function DocumentManagementLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <SidebarLayout appId="document_management">{children}</SidebarLayout>;
}
