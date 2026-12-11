export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function FacilityLayout({ children }: { children: React.ReactNode }) {
  // Not every deployment offers Facility (e.g. the Kenya region) — blocked at
  // the layout level so a direct URL/deep link is denied, not just hidden
  // from the App Launcher.
  return (
    <SidebarLayout appId="facility" enforceRegionGate>
      {children}
    </SidebarLayout>
  );
}
