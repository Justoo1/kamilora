"use client";

// Dashboard pages require authentication and must not be statically prerendered.
export const dynamic = "force-dynamic";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/context/auth-context";
import { Topbar } from "@/components/app-launcher/Topbar";
import { SynapseRealtime } from "@/app/(dashboard)/synapse/components/SynapseRealtime";
import { CallLayer } from "@/app/(dashboard)/synapse/components/calls/CallLayer";
import { AssistantWidget } from "@/components/shared/AssistantWidget";
import { OfficeNetworkOnly } from "@/components/shared/OfficeNetworkOnly";
import { Toaster } from "@/components/shared/Toaster";
import { loginPathForCurrentPage } from "@/lib/login-redirect";
import { isRouteOpenOffNetwork } from "@/lib/remote-access";
import { isRouteOpenWhenOff } from "@/lib/tenants";
import { SchoolSwitchedOff } from "@/components/tenants/SchoolSwitchedOff";
import { OfflineShell } from "@/components/offline/OfflineShell";
import { OfflineSync } from "@/components/offline/OfflineSync";

function FullPageSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background">
      <span
        className="size-7 rounded-full border-2 border-primary/30 border-t-primary animate-spin"
        aria-label="Loading"
      />
    </div>
  );
}

function DashboardGuard({ children }: { children: React.ReactNode }) {
  const { state } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  // A family's portal account has no business in the staff app: its home is
  // the portal (the server refuses every staff route to it anyway).
  const portalAccount = state.status === "authenticated" && Boolean(state.user.portal_kind);

  useEffect(() => {
    if (state.status === "unauthenticated") {
      router.replace(loginPathForCurrentPage());
    } else if (portalAccount) {
      router.replace("/portal");
    }
  }, [state.status, portalAccount, router]);

  if (state.status === "loading" || portalAccount) return <FullPageSpinner />;
  if (state.status === "unauthenticated") return null;
  if (state.status === "offline") return <OfflineShell>{children}</OfflineShell>;

  // Outside the office network only the user's apps available from home
  // answer (lib/remote-access.ts); the widgets of the others stay off.
  const { off_network: offNetwork, remote_apps: remoteApps, school } = state.user;
  const homeApps = remoteApps ?? [];
  // A switched-off or closed school (lib/tenants.ts) keeps only Settings →
  // Subscription: the server refuses everything else.
  const schoolShut = school?.state === "off" || school?.state === "closed";
  if (schoolShut && !isRouteOpenWhenOff(pathname)) {
    return (
      <>
        <Toaster />
        <SchoolSwitchedOff isAdmin={state.user.is_admin} closed={school?.state === "closed"} />
      </>
    );
  }

  return (
    <>
      {/* Global realtime: opens the Synapse SSE stream + seeds unread counts for
          every dashboard page, so notifications arrive outside the Synapse app. */}
      {(!offNetwork || homeApps.includes("synapse")) && (
        <>
          <SynapseRealtime />
          {/* Synapse calls: ring and keep the call going on every page. They
              ride Synapse's event stream, so they go where Synapse goes. */}
          <CallLayer />
        </>
      )}
      {/* Floating assistant bubble — every dashboard page except /ai-assistant
          itself; renders nothing for users without the ai_assistant app. */}
      {!offNetwork && <AssistantWidget />}
      <OfflineSync />
      <Toaster />
      {offNetwork && !isRouteOpenOffNetwork(pathname, homeApps) ? (
        <OfficeNetworkOnly remoteApps={homeApps} />
      ) : (
        children
      )}
    </>
  );
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const { state } = useAuth();
  // The installable app (manifest) is offered on the app's own pages only,
  // never on a school's public website.
  const manifest = <link rel="manifest" href="/app.webmanifest" />;
  if (state.status === "offline") {
    return (
      <>
        {manifest}
        <DashboardGuard>{children}</DashboardGuard>
        <Toaster />
      </>
    );
  }
  return (
    <div className="min-h-screen bg-background">
      {manifest}
      <Topbar />
      <main>
        <DashboardGuard>{children}</DashboardGuard>
      </main>
    </div>
  );
}
