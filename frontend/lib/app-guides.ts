import { apiClient } from "@/lib/api-client";

/** A single PDF user guide for one app, per company — replace-on-upload, no
 *  version history. Generic across every module: pass whichever `appName`
 *  matches that module's own `require_permission(app_name, ...)` string. */
export interface AppUserGuide {
  app_name: string;
  file_name: string | null;
  uploaded_at: string | null;
  uploaded_by_email: string | null;
}

export function getAppGuide(appName: string): Promise<AppUserGuide> {
  return apiClient.get<AppUserGuide>(`/app_guides/${appName}`);
}

/** Backend-rendered PDF of the app's uploaded guide, opened via `window.open` on a blob URL. */
export function fetchAppGuidePdf(appName: string): Promise<Blob> {
  return apiClient.getBlob(`/app_guides/${appName}/pdf?inline=true`);
}

export function uploadAppGuide(appName: string, file: File): Promise<AppUserGuide> {
  const form = new FormData();
  form.append("file", file);
  return apiClient.patchForm<AppUserGuide>(`/app_guides/${appName}`, form);
}

export function removeAppGuide(appName: string): Promise<void> {
  return apiClient.delete(`/app_guides/${appName}`);
}
