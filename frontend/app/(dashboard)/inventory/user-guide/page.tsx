"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

export default function InventoryUserGuidePage() {
  const perms = useAppPermissions("inventory");
  return (
    <AppUserGuidePage
      appName="inventory"
      appLabel="Inventory"
      canManage={perms.has("configure")}
    />
  );
}
