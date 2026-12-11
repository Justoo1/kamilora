// Settings pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="settings">{children}</SidebarLayout>;
}
