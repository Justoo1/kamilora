"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** Veterinary Care's PDF user guide, through the platform's one-guide-per-app
 *  page. Uploading or replacing it needs the app's `configure` right on the
 *  server (Manager), so only that tier sees the controls; anyone in the app
 *  can read it. */
export default function VeterinaryUserGuidePage() {
  const perms = useAppPermissions("veterinary");
  return (
    <AppUserGuidePage
      appName="veterinary"
      appLabel="Veterinary Care"
      canManage={perms.has("configure")}
    />
  );
}
