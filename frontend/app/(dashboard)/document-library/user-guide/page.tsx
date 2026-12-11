"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** The Document Library's PDF user guide, through the platform's
 *  one-guide-per-app page. Replacing it needs `configure` on the server
 *  (Document Manager or Admin), so only they see the controls; anyone in the
 *  library can read it. */
export default function DocumentLibraryUserGuidePage() {
  const perms = useAppPermissions("document_library");
  return (
    <AppUserGuidePage
      appName="document_library"
      appLabel="Document Library"
      canManage={perms.has("configure")}
    />
  );
}
