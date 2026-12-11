"use client";

import { AppUserGuidePage } from "@/components/shared/AppUserGuidePage";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** The Employees app's PDF user guide, through the platform's one-guide-per-app
 *  page. It's stored under `hr_employees` (the app's main sub-app): uploading or
 *  replacing it needs that sub-app's `configure` right on the server (Employee
 *  Admin), so only that tier sees the controls; anyone in the app can read it. */
export default function HrUserGuidePage() {
  const perms = useAppPermissions("hr_employees");
  return (
    <AppUserGuidePage appName="hr_employees" appLabel="Employees" canManage={perms.has("configure")} />
  );
}
