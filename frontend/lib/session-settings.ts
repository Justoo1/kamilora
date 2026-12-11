/**
 * Session limits on Settings → Technical → Session Management (administrators
 * only). Mirrors backend/app/api/v1/auth/schemas.py SessionSettings*.
 *
 * Each figure follows the stack's environment value until an administrator
 * changes it; sending `null` for a field puts it back to that default.
 */

import { apiClient } from "@/lib/api-client";

export type SessionLimitField =
  | "idle_timeout_minutes"
  | "idle_warning_seconds"
  | "max_session_hours";

export interface SessionLimitValues {
  /** 0 = off */
  idle_timeout_minutes: number;
  idle_warning_seconds: number;
  /** 0 = off */
  max_session_hours: number;
}

export interface SessionSettings extends SessionLimitValues {
  /** This stack's environment values, which a field follows until changed. */
  defaults: SessionLimitValues;
  /** Fields set on the page rather than following the environment. */
  customized: SessionLimitField[];
  updated_by_name: string | null;
  updated_at: string | null;
}

/** Only the fields being changed; `null` = back to the default. */
export type SessionSettingsUpdate = Partial<Record<SessionLimitField, number | null>>;

export interface SessionSettingsPreview {
  /** Signed-in sessions the change would end (at their next renewal). */
  sessions_ending: number;
  includes_you: boolean;
  /** The access-token lifetime: every session renews within this. */
  ends_within_minutes: number;
}

export function getSessionSettings(): Promise<SessionSettings> {
  return apiClient.get<SessionSettings>("/auth/session-settings");
}

export function updateSessionSettings(
  payload: SessionSettingsUpdate,
): Promise<SessionSettings> {
  return apiClient.patch<SessionSettings>("/auth/session-settings", payload);
}

export function previewSessionSettings(
  payload: SessionSettingsUpdate,
): Promise<SessionSettingsPreview> {
  return apiClient.post<SessionSettingsPreview>(
    "/auth/session-settings/preview",
    payload,
  );
}
