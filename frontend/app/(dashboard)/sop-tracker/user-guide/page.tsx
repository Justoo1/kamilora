"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

export default function SopUserGuidePage() {
  const perms = useAppPermissions("sop_tracker");
  return (
    <AppUserGuidePage appName="sop_tracker" appLabel="Procedures" canManage={perms.has("configure")} />
  );
}
