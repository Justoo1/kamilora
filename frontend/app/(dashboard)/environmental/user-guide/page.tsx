"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** Environmental's PDF user guide, through the platform's one-guide-per-app page.
 *  Uploading or replacing it needs the app's `configure` right on the server,
 *  so only that tier sees the controls; anyone in the app can read it. */
export default function EnvironmentalUserGuidePage() {
  const perms = useAppPermissions("environmental");
  return (
    <AppUserGuidePage appName="environmental" appLabel="Environmental" canManage={perms.has("configure")} />
  );
}
