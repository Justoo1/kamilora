"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** QADM's PDF user guide, through the platform's one-guide-per-app page.
 *  Uploading or replacing it needs the app's `configure` right on the server,
 *  so only that tier sees the controls; anyone in the app can read it. */
export default function QadmUserGuidePage() {
  const perms = useAppPermissions("qadm");
  return (
    <AppUserGuidePage appName="qadm" appLabel="QADM" canManage={perms.has("configure")} />
  );
}
