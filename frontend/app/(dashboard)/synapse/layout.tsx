// Synapse pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

import { SynapseShortcuts } from "./components/SynapseShortcuts";

export default function SynapseLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Realtime/unread seeding is mounted globally in the dashboard layout
  // (so notifications work outside the Synapse app), not here.
  return (
    <SidebarLayout appId="synapse">
      <SynapseShortcuts />
      {children}
    </SidebarLayout>
  );
}
