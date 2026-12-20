"use client";

import { Suspense } from "react";
import { useAuth } from "@/context/auth-context";
import { AppLauncherClient } from "@/components/app-launcher/AppLauncherClient";
import { AppLauncherSkeleton } from "@/components/app-launcher/AppLauncherSkeleton";
import { SetupPrompt } from "@/components/tenants/SetupPrompt";
import { OPERATOR_APP, getAppsForUser, grantedAppNames } from "@/lib/apps-registry";

export default function AppsPage() {
  const { state } = useAuth();

  if (state.status === "loading") return <AppLauncherSkeleton />;
  if (state.status !== "authenticated") return null; // DashboardGuard / proxy handles redirect

  const { user } = state;
  const granted = [
    ...getAppsForUser(user.is_admin, grantedAppNames(user), user.enabled_apps),
    // The people who run the server get the operator console (lib/tenants.ts).
    ...(user.is_operator ? [OPERATOR_APP] : []),
  ];
  // Outside the office network only the apps available from home answer
  // (lib/remote-access.ts); the rest would only show a refusal.
  const apps = user.off_network
    ? granted.filter((app) => (user.remote_apps ?? []).includes(app.id))
    : granted;
  const notice = user.off_network
    ? "You're outside the office network, so only the apps available to you from here are shown."
    : undefined;

  return (
    <Suspense fallback={<AppLauncherSkeleton />}>
      <AppLauncherClient
        apps={apps}
        userName={user.full_name ?? undefined}
        currentAppId={undefined}
        notice={notice}
        banner={user.is_admin && user.school && !user.school.setup_done ? <SetupPrompt /> : undefined}
      />
    </Suspense>
  );
}
