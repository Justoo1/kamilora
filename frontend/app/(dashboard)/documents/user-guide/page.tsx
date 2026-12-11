"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** Documents' PDF user guide, through the platform's one-guide-per-app page.
 *  Anyone in the app can read it; replacing it needs the app's `configure`
 *  right on the server (the Document Management Manager), so only a Manager sees
 *  the upload controls. */
export default function DocumentManagementUserGuidePage() {
  const perms = useAppPermissions("document_management");
  return (
    <AppUserGuidePage
      appName="document_management"
      appLabel="Documents"
      canManage={perms.has("configure")}
    />
  );
}
