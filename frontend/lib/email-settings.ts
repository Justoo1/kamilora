/**
 * Notification emails on Settings → Technical → Email Configuration
 * (administrators only). Mirrors backend/app/api/v1/company/schemas.py
 * EmailSettings* and the kinds in backend/app/core/email_settings.py.
 *
 * Sign-in emails (activation, password reset, codes) and emails a user writes
 * themselves always go; every other kind is switched here. A kind nobody has
 * switched follows the server's default (`default_enabled`).
 */

import { apiClient } from "@/lib/api-client";

export interface EmailKindSetting {
  key: string;
  /** The app it belongs to, e.g. "Synapse" — the page groups by it. */
  area: string;
  label: string;
  description: string;
  enabled: boolean;
  /** False = follows `default_enabled`. */
  customized: boolean;
}

export interface EmailSettings {
  default_enabled: boolean;
  kinds: EmailKindSetting[];
  updated_by_name: string | null;
  updated_at: string | null;
}

export function getEmailSettings(): Promise<EmailSettings> {
  return apiClient.get<EmailSettings>("/company/email-settings");
}

/** Only the kinds being changed: key → on/off. */
export function updateEmailSettings(settings: Record<string, boolean>): Promise<EmailSettings> {
  return apiClient.patch<EmailSettings>("/company/email-settings", { settings });
}
