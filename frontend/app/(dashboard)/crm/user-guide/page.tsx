"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

export default function CrmUserGuidePage() {
  const perms = useAppPermissions("crm");
  return <AppUserGuidePage appName="crm" appLabel="CRM" canManage={perms.has("configure")} />;
}
