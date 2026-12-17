// The family portal: every page needs a session (except accepting an
// invitation) — skip static prerendering.
export const dynamic = "force-dynamic";

import { PortalShell } from "@/components/portal/family/PortalShell";

export default function PortalLayout({ children }: { children: React.ReactNode }) {
  return <PortalShell>{children}</PortalShell>;
}
