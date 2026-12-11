// Send people back to the page they were heading for after they sign in.
//
// Anyone bounced to /login on the way to a page (no session cookie, or a
// session that ended under them) arrives as /login?next=<that page>, and
// signing in continues there instead of always landing on the app launcher.
// A deliberate Log out goes to a plain /login: the next person to sign in on
// a shared machine shouldn't land on the previous user's page.

export const DEFAULT_AFTER_LOGIN = "/apps";

export const NEXT_PARAM = "next";

// Pages a signed-in user has no business being sent back to — returning to
// one would loop straight back to sign-in.
const AUTH_PATHS = [
  "/login",
  "/sso-callback",
  "/activate",
  "/forgot-password",
  "/reset-password",
  "/verify-email",
];

// SSO leaves the site (Microsoft, then the backend), so the destination rides
// in sessionStorage instead of the URL and /sso-callback picks it up.
const SSO_NEXT_KEY = "kamilora_login_next";

/**
 * `raw` as a same-site page path (pathname + query + hash), or null if it is
 * anything else. `next` comes from the URL, so it is untrusted: an absolute
 * or protocol-relative URL would make sign-in an open redirect.
 */
export function safeNextPath(raw: string | null | undefined): string | null {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) {
    return null;
  }
  let url: URL;
  try {
    url = new URL(raw, "http://same.site");
  } catch {
    return null;
  }
  if (url.origin !== "http://same.site") return null;
  if (url.pathname === "/" || AUTH_PATHS.some((p) => url.pathname.startsWith(p))) {
    return null;
  }
  return url.pathname + url.search + url.hash;
}

/** The sign-in page, remembering `path` (when it is a page worth returning to). */
export function loginPathFor(path: string | null | undefined): string {
  const next = safeNextPath(path);
  return next ? `/login?${NEXT_PARAM}=${encodeURIComponent(next)}` : "/login";
}

/** The sign-in page, remembering the page the browser is on now. */
export function loginPathForCurrentPage(): string {
  return loginPathFor(window.location.pathname + window.location.search);
}

/** Where to go once signed in: the login URL's `next`, else the launcher. */
export function afterLoginPath(): string {
  const next = new URLSearchParams(window.location.search).get(NEXT_PARAM);
  return safeNextPath(next) ?? DEFAULT_AFTER_LOGIN;
}

/** Carry the current `next` across the SSO round trip. */
export function rememberNextForSso(): void {
  try {
    sessionStorage.setItem(SSO_NEXT_KEY, afterLoginPath());
  } catch {
    /* storage blocked — SSO then lands on the launcher */
  }
}

/** Where to go after SSO. Left in storage (every SSO start overwrites it), so
 * a re-run of the callback's effect lands in the same place. */
export function nextAfterSso(): string {
  try {
    return safeNextPath(sessionStorage.getItem(SSO_NEXT_KEY)) ?? DEFAULT_AFTER_LOGIN;
  } catch {
    return DEFAULT_AFTER_LOGIN;
  }
}
