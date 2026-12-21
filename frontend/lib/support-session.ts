/**
 * A support session in this browser tab (Phase 15e, backend
 * `tenants/support.py`). An operator opens a school from the console while
 * its support access is on; the tab keeps the support ticket in
 * sessionStorage (this tab only, kept across reloads) and every API request
 * of the tab carries it as `X-Support-Ticket`, so the server answers as the
 * school's hidden support account, read-only. The operator's own sign-in is
 * untouched: other tabs, refresh and sign-in routes stay theirs.
 */

const KEY = "support-session";
export const SUPPORT_HEADER = "X-Support-Ticket";

export type SupportSession = {
  ticket: string;
  /** ISO time the ticket stops working. */
  until: string;
  schoolName: string;
  /** The school's page in the console, to go back to. */
  accountId: string;
};

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

export function getSupportSession(): SupportSession | null {
  const raw = storage()?.getItem(KEY);
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as SupportSession;
    return value && typeof value.ticket === "string" ? value : null;
  } catch {
    return null;
  }
}

export function setSupportSession(session: SupportSession): void {
  storage()?.setItem(KEY, JSON.stringify(session));
}

export function clearSupportSession(): void {
  storage()?.removeItem(KEY);
}

/** The ticket to send with a request to `path`; sign-in's own routes never
 * carry it (they stay the operator's). */
export function supportTicketFor(path: string): string | null {
  if (path === "/auth" || path.startsWith("/auth/")) return null;
  return getSupportSession()?.ticket ?? null;
}

/** The support session's start page: the ticket rides in the fragment, so
 * it never reaches a server log. */
export function supportStartUrl(session: SupportSession): string {
  const params = new URLSearchParams({
    t: session.ticket,
    u: session.until,
    n: session.schoolName,
    a: session.accountId,
  });
  return `/operator/open-school#${params.toString()}`;
}

export function parseSupportStart(hash: string): SupportSession | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const ticket = params.get("t");
  const until = params.get("u");
  const accountId = params.get("a");
  if (!ticket || !until || !accountId) return null;
  return { ticket, until, accountId, schoolName: params.get("n") ?? "" };
}

/** Leave: forget the ticket and go back to the school's page in the console. */
export function leaveSupportSession(): void {
  const session = getSupportSession();
  clearSupportSession();
  window.location.replace(session ? `/operator/schools/${session.accountId}` : "/operator/schools");
}
