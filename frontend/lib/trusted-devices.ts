import { apiClient } from "@/lib/api-client";

/** A browser that skips the emailed sign-in code (backend
 *  auth/trusted_devices.py). The token itself lives only in an HttpOnly
 *  cookie — the browser stores and sends it because every auth call uses
 *  `credentials: "include"`; JavaScript never sees it. */
export interface TrustedDevice {
  id: string;
  label: string | null;
  ip_address: string | null;
  created_at: string | null;
  last_used_at: string | null;
  expires_at: string;
  /** This is the browser making the request. */
  current: boolean;
}

export function getTrustedDevices(): Promise<TrustedDevice[]> {
  return apiClient.get<TrustedDevice[]>("/auth/trusted-devices");
}

export function removeTrustedDevice(id: string): Promise<null> {
  return apiClient.delete<null>(`/auth/trusted-devices/${id}`);
}

export function removeAllTrustedDevices(): Promise<null> {
  return apiClient.delete<null>("/auth/trusted-devices");
}

/** Admin: every browser of `userId` asks for the code again. */
export function adminForgetTrustedDevices(userId: string): Promise<null> {
  return apiClient.delete<null>(`/auth/trusted-devices/users/${userId}`);
}
