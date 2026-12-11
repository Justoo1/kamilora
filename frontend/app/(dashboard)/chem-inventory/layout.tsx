// All chem-inventory pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function ChemInventoryLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="chem-inventory">{children}</SidebarLayout>;
}
