"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** Supply Ordering's PDF user guide, through the platform's one-guide-per-app
 *  page. Uploading or replacing it needs the app's `configure` right on the
 *  server, which only platform admins hold here, so only they see the controls. */
export default function SupplyOrderingUserGuidePage() {
  const perms = useAppPermissions("supply_ordering");
  return (
    <AppUserGuidePage
      appName="supply_ordering"
      appLabel="Supply Ordering"
      canManage={perms.has("configure")}
    />
  );
}
