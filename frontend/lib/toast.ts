/**
 * App-wide toasts (QA common bug CB-21: "Saving gives no confirmation").
 *
 * Call `toast("Saved")` after every successful save. `<Toaster />` is mounted
 * once in the dashboard layout; this module just dispatches a window event so
 * it can be called from anywhere — a mutation's onSuccess, a plain function —
 * without a provider.
 *
 * A `warning` is something to act on (stock running low, 2026-10-20): it can
 * carry a link to where to act, and stays up longer than a "Saved".
 */

export type ToastTone = "success" | "error" | "info" | "warning";

export interface ToastLink {
  label: string;
  href: string;
}

export interface ToastDetail {
  id: number;
  message: string;
  tone: ToastTone;
  link?: ToastLink;
  /** How long it stays up, in milliseconds. */
  duration?: number;
}

export const TOAST_EVENT = "kamilora:toast";

let nextId = 1;

export function toast(
  message: string,
  tone: ToastTone = "success",
  options: { link?: ToastLink; duration?: number } = {},
) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<ToastDetail>(TOAST_EVENT, {
      detail: { id: nextId++, message, tone, ...options },
    }),
  );
}
