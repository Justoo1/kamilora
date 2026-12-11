"use client";

import type { ReactNode } from "react";
import { useAuth } from "@/context/auth-context";
import {
  useAppPermissions,
  type PermissionAction,
} from "@/lib/use-app-permissions";

/**
 * Gate any subtree behind a per-sub-resource permission.
 *
 * Two roles:
 *  - Page guard:  <PermissionGate appId="hr_departments" action="read" fallback={<AccessDenied />}>…</PermissionGate>
 *  - Inline gate: <PermissionGate appId="hr_departments" action="delete"><DeleteButton /></PermissionGate>
 *
 * `appId` is the backend `app_name` (e.g. "hr_employees", "hr_departments").
 * This is a UX layer only — the backend remains the source of truth.
 */
export function PermissionGate({
  appId,
  action,
  children,
  fallback = null,
}: {
  appId: string;
  /** Single action or array of actions — access is granted if the user has ANY of them. */
  action: PermissionAction | PermissionAction[];
  children: ReactNode;
  fallback?: ReactNode;
}) {
  const { state } = useAuth();
  const perms = useAppPermissions(appId);

  // While auth is resolving, show a lightweight spinner rather than flashing the fallback.
  if (state.status === "loading") {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <span
          className="size-6 rounded-full border-2 border-primary/30 border-t-primary animate-spin"
          aria-label="Loading"
        />
      </div>
    );
  }

  const allowed = Array.isArray(action)
    ? action.some((a) => perms.has(a))
    : perms.has(action);

  return allowed ? <>{children}</> : <>{fallback}</>;
}
