import { apiClient } from "@/lib/api-client";

/**
 * The tenant's user directory — the one source for "who can I pick?".
 *
 * Every user picker in the product used to read `/users/all`, which is gated on
 * the `users` app right. No module role holds that, so the pickers came back
 * empty for a Contact Admin, an Employee Admin, an SOP owner-setter and so on
 * (NAP-201, NAP-202). `/users/directory` carries only what a picker needs and is
 * gated on being authenticated with a tenant instead.
 *
 * `/users/all` still exists and still needs `users: read` — it backs
 * Settings ▸ Users, which shows groups, admin and lock state. Reach for that one
 * only when administering an account, never to fill a dropdown.
 */
export interface DirectoryUser {
  id: string;
  email: string;
  full_name: string | null;
  active: boolean;
}

/**
 * `activeOnly` is the caller's choice because the two kinds of picker want
 * opposite things. Anything that assigns accountability — an SOP owner, an
 * approver — must not offer an account that cannot log in to act. A picker that
 * merely links or labels a record wants the full list, or an existing link to a
 * since-deactivated user looks like it was never set.
 */
export function listUserDirectory(
  { activeOnly = false }: { activeOnly?: boolean } = {},
): Promise<DirectoryUser[]> {
  return apiClient.get<DirectoryUser[]>(
    activeOnly ? "/users/directory?active_only=true" : "/users/directory",
  );
}
