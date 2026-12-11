// All veterinary pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function VeterinaryLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="veterinary">{children}</SidebarLayout>;
}
