export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function ProductsLayout({ children }: { children: React.ReactNode }) {
  // Products is a sub-resource of Inventory — render the CRUD routes under the
  // Inventory sidebar. The bare /products index redirects into the dashboard tab.
  return <SidebarLayout appId="inventory">{children}</SidebarLayout>;
}
