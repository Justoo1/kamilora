import { ApiError, apiClient } from "@/lib/api-client";

// ── Types ─────────────────────────────────────────────────────────────────────

export type ChatterMessageType = "comment" | "note" | "tracking";

export interface ChatterAuthor {
  id: string;
  full_name: string | null;
  email: string | null;
  picture: string | null;
}

export interface TrackingValue {
  field_name: string;
  field_label: string;
  old_value: string | null;
  new_value: string | null;
  field_type: string | null;
}

export interface ChatterMessage {
  id: string;
  res_model: string;
  res_id: string;
  /** Set on a message from a related thread shown in this one (an SOP
   *  revision's "Rev 2" in its document's Audit Trail). */
  thread_label?: string | null;
  author: ChatterAuthor | null;
  message_type: ChatterMessageType;
  body: string | null;
  is_internal: boolean;
  /** An audit entry the system wrote; never deletable (CB-26). */
  is_system?: boolean;
  /** "ai_assistant" when the change behind this entry was made through the
   *  AI Assistant (the author is still the user who approved it). */
  via?: string | null;
  tracking_values: TrackingValue[];
  created_at: string;
}

export interface Follower {
  user_id: string;
  full_name: string | null;
  email: string | null;
  picture: string | null;
}

export interface PostMessageInput {
  body: string;
  is_internal?: boolean;
  message_type?: Exclude<ChatterMessageType, "tracking">;
  mentioned_user_ids?: string[];
}

// ── API ─────────────────────────────────────────────────────────────────────

export function getThread(
  resModel: string,
  resId: string,
  params?: { limit?: number; before?: string },
): Promise<ChatterMessage[]> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.before) qs.set("before", params.before);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiClient.get<ChatterMessage[]>(
    `/chatter/${resModel}/${resId}/messages${suffix}`,
  );
}

/** How long the thread is — the timeline shows a page and says how many older
 *  messages there are. */
export function getThreadCount(resModel: string, resId: string): Promise<{ total: number }> {
  return apiClient.get<{ total: number }>(`/chatter/${resModel}/${resId}/messages/count`);
}

export function postMessage(
  resModel: string,
  resId: string,
  input: PostMessageInput,
): Promise<ChatterMessage> {
  return apiClient.post<ChatterMessage>(
    `/chatter/${resModel}/${resId}/messages`,
    input,
  );
}

export function deleteMessage(messageId: string): Promise<void> {
  return apiClient.delete<void>(`/chatter/messages/${messageId}`);
}

export function getFollowers(
  resModel: string,
  resId: string,
): Promise<Follower[]> {
  return apiClient.get<Follower[]>(`/chatter/${resModel}/${resId}/followers`);
}

export function addFollower(
  resModel: string,
  resId: string,
  userId: string,
): Promise<Follower[]> {
  return apiClient.post<Follower[]>(`/chatter/${resModel}/${resId}/followers`, {
    user_id: userId,
  });
}

export function removeFollower(
  resModel: string,
  resId: string,
  userId: string,
): Promise<void> {
  return apiClient.delete<void>(
    `/chatter/${resModel}/${resId}/followers/${userId}`,
  );
}

/**
 * Turn a failed chatter call into a sentence that says what actually happened.
 *
 * Every path in the thread UI used to collapse into one generic line — or, for
 * follow and delete, into nothing at all. So a permission problem, a record you
 * are not allowed to see, an expired session and a server fault were
 * indistinguishable. That is why an invited SOP reviewer's 403 read as "the
 * activity log is broken" rather than "you have not been granted this", and it
 * cost a round trip to diagnose.
 *
 * `action` completes the sentence, e.g. "post that message".
 */
export function chatterErrorMessage(
  error: unknown,
  action = "load the activity log",
): string {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return "Your session has expired. Sign in again to continue.";
    }
    if (error.status === 403) {
      return `You don't have permission to ${action}. Ask an administrator for access to this record.`;
    }
    if (error.status === 404) {
      // The record is not shared with this caller, or it is gone. Chatter
      // answers 404 rather than 403 for a record you may not see, matching how
      // the owning module hides rows.
      return `Couldn't ${action} — this record isn't available to you, or it has been removed.`;
    }
    if (error.status >= 500) {
      return `The server couldn't ${action} (error ${error.status}). Try again shortly.`;
    }
    if (error.message) return error.message;
  }
  return `Couldn't ${action}. Check your connection and try again.`;
}
