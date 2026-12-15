import { apiClient } from "@/lib/api-client";

/**
 * Apps available from home (backend `auth/remote_access.py`).
 *
 * A user with a sign-in IP list who is outside it (`/users/me`
 * `off_network`) only reaches their `remote_apps`; the server refuses the
 * rest with this code. The browser hides the other launcher cards and shows
 * a notice instead of an app's page, so nobody meets a page of 403s.
 */
export const OFFICE_ONLY_CODE = "office_network_only";

/** Fired by the API client when the server answers OFFICE_ONLY_CODE: the
 *  user has left the office since `/users/me` was last read. */
export const OFFICE_ONLY_EVENT = "auth:office-network-only";

/** Pages that work from anywhere, whatever the user's home apps: the
 *  launcher itself, and the device's own offline pages (they read only what
 *  is stored on the device; its downloads and syncs still go through the
 *  server's office-network check, which queues changes until back on it). */
const ALWAYS_OPEN_SEGMENTS = new Set(["apps", "offline"]);

/** Whether `pathname` (a dashboard route) may be shown to a user outside the
 *  office network. An app's pages live under `/<app id>`, which is also the
 *  backend module name in `remote_apps`. */
export function isRouteOpenOffNetwork(
  pathname: string,
  remoteApps: string[] | null | undefined,
): boolean {
  const segment = pathname.split("/").filter(Boolean)[0] ?? "apps";
  return ALWAYS_OPEN_SEGMENTS.has(segment) || (remoteApps ?? []).includes(segment);
}

export type RemoteAppOption = { key: string; label: string };

/** The apps that can be made available from home (admin, Settings → Users). */
export function listRemoteAppOptions() {
  return apiClient.get<RemoteAppOption[]>("/users/remote-apps");
}
