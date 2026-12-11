"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** Facility's PDF user guide, through the platform's one-guide-per-app page.
 *  Uploading or replacing it needs the app's `configure` right on the server,
 *  so only that tier sees the controls; anyone in the app can read it. */
export default function FacilityUserGuidePage() {
  const perms = useAppPermissions("facility");
  return (
    <AppUserGuidePage appName="facility" appLabel="Facility" canManage={perms.has("configure")} />
  );
}
