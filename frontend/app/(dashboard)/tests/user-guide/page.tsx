"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

export default function TestManagementUserGuidePage() {
  const perms = useAppPermissions("test_management");
  return (
    <AppUserGuidePage
      appName="test_management"
      appLabel="Test System Management"
      canManage={perms.has("configure")}
    />
  );
}
