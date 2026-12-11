export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function PurchaseLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <SidebarLayout appId="purchase">
      {children}
    </SidebarLayout>
  );
}
