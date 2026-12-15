// One token refresh at a time — across every tab of this browser, not just
// within one.
//
// Every tab shares the same rotating HttpOnly refresh cookie and the same CSRF
// cookie, and every refresh replaces both. Uncoordinated, tabs raced each other:
// a reload, a tab regaining focus and each tab's own refresh timer could all
// fire together, stepping on each other's freshly rotated cookies (a stale
// refresh token reads as a "session revoked" kick, a stale CSRF header as a
// 403) and spending the refresh rate limit. Each of those used to end in a
// sign-out.
//
// Here a refresh runs under a Web Lock shared by all tabs, so they queue
// instead of overlapping. A tab that refreshed broadcasts the new access token,
// and a tab that was waiting in line takes that token rather than rotating
// again. Without Web Locks (very old browsers, jsdom) it degrades to the
// per-tab de-duplication this module also does.
//
// Vanilla module (no React) so lib/api-client.ts and context/auth-context.tsx
// share the single in-flight refresh.

import { authStore } from "@/store/auth-store";
import { getDeviceId } from "@/lib/device-id";

export type RefreshOutcome =
  | { outcome: "ok"; token: string }
  /** Another login kicked this session (offer reclaim). */
  | { outcome: "revoked" }
  /** Refresh cookie gone or lapsed — a natural inactivity timeout. */
  | { outcome: "expired" }
  /** The server ended the session at a limit: no activity for
   *  SESSION_IDLE_TIMEOUT_MINUTES, or SESSION_MAX_HOURS since sign-in. */
  | { outcome: "idle" }
  | { outcome: "max_age" }
  /** 429 / 5xx / network / CSRF hiccup — the session may well be fine; retry. */
  | { outcome: "transient" }
  /** The account was deactivated: the session is over, and a device holding
   *  data for offline use deletes it (lib/offline/device.ts). */
  | { outcome: "inactive" }
  /** Any other refusal — the session is not usable. */
  | { outcome: "failed" };

/** Messages between tabs on the "kamilora-auth" channel. */
export type AuthBroadcast =
  | { type: "refreshed"; token: string; at: number }
  | { type: "logout" };

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const LOCK_NAME = "kamilora-refresh";
const CHANNEL_NAME = "kamilora-auth";
/** A token another tab got this recently is reused instead of rotating again. */
const SHARED_TOKEN_FRESH_MS = 5_000;

let inFlight: Promise<RefreshOutcome> | null = null;
let lastRefresh: { token: string; at: number } | null = null;

const channel: BroadcastChannel | null =
  typeof window !== "undefined" && typeof BroadcastChannel !== "undefined"
    ? new BroadcastChannel(CHANNEL_NAME)
    : null;

const listeners = new Set<(msg: AuthBroadcast) => void>();

channel?.addEventListener("message", (ev: MessageEvent<AuthBroadcast>) => {
  const msg = ev.data;
  if (msg?.type === "refreshed" && typeof msg.token === "string") {
    lastRefresh = { token: msg.token, at: msg.at };
    // Same browser, same user, same fingerprint — the sibling's token is valid
    // here too, so requests from this tab stop needing a refresh of their own.
    authStore.getState().setAccessToken(msg.token);
  }
  for (const fn of listeners) fn(msg);
});

/** Subscribe to messages from sibling tabs. Returns an unsubscribe function. */
export function onAuthBroadcast(fn: (msg: AuthBroadcast) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Tell sibling tabs the user signed out, so they leave too. */
export function broadcastLogout(): void {
  lastRefresh = null;
  channel?.postMessage({ type: "logout" } satisfies AuthBroadcast);
}

function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)kamilora_csrf_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

async function postRefresh(): Promise<Response> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Device-Id": getDeviceId(),
  };
  const csrf = getCsrfToken();
  if (csrf) headers["X-CSRF-Token"] = csrf;
  return fetch(`${API_BASE}/auth/refresh-token`, {
    method: "POST",
    credentials: "include",
    headers,
  });
}

async function readCode(res: Response): Promise<string | null> {
  const data = await res.json().catch(() => null);
  if (typeof data?.code === "string") return data.code;
  if (typeof data?.detail === "string") return data.detail;
  return null;
}

/** One refresh request, classified. */
async function requestRefresh(): Promise<RefreshOutcome> {
  try {
    let res = await postRefresh();

    // A CSRF refusal means the header and cookie disagreed — usually a sibling
    // tab replaced the cookie a moment ago. Re-issue the CSRF cookie and try
    // once more rather than treating it as a dead session.
    if (res.status === 403) {
      const code = await readCode(res);
      if (code && code.toLowerCase().includes("csrf")) {
        await fetch(`${API_BASE}/auth/csrf-token`, { credentials: "include" }).catch(
          () => null,
        );
        res = await postRefresh();
      } else {
        return { outcome: "failed" };
      }
    }

    if (res.ok) {
      const data = await res.json().catch(() => null);
      const token = typeof data?.access_token === "string" ? data.access_token : null;
      return token ? { outcome: "ok", token } : { outcome: "transient" };
    }
    if (res.status === 429 || res.status >= 500 || res.status === 403) {
      return { outcome: "transient" };
    }
    const code = await readCode(res);
    if (code === "session_revoked") return { outcome: "revoked" };
    if (code === "session_expired") return { outcome: "expired" };
    if (code === "session_idle") return { outcome: "idle" };
    if (code === "session_max_age") return { outcome: "max_age" };
    if (code === "account_inactive") return { outcome: "inactive" };
    return { outcome: "failed" };
  } catch {
    // Offline, DNS, aborted — nothing says the session is over.
    return { outcome: "transient" };
  }
}

async function refreshUnderLock(): Promise<RefreshOutcome> {
  // While we queued for the lock a sibling may already have refreshed.
  if (lastRefresh && Date.now() - lastRefresh.at < SHARED_TOKEN_FRESH_MS) {
    return { outcome: "ok", token: lastRefresh.token };
  }
  const result = await requestRefresh();
  if (result.outcome === "ok") {
    lastRefresh = { token: result.token, at: Date.now() };
    authStore.getState().setAccessToken(result.token);
    channel?.postMessage({
      type: "refreshed",
      token: result.token,
      at: lastRefresh.at,
    } satisfies AuthBroadcast);
  }
  return result;
}

function withCrossTabLock<T>(fn: () => Promise<T>): Promise<T> {
  const locks =
    typeof navigator !== "undefined"
      ? (navigator as Navigator & { locks?: LockManager }).locks
      : undefined;
  if (locks?.request) {
    return locks.request(LOCK_NAME, { mode: "exclusive" }, fn) as Promise<T>;
  }
  return fn();
}

/**
 * Refresh the session. Concurrent callers in this tab share one request, and
 * tabs take turns. Never throws.
 */
export function refreshSession(): Promise<RefreshOutcome> {
  if (!inFlight) {
    inFlight = withCrossTabLock(refreshUnderLock).finally(() => {
      inFlight = null;
    });
  }
  return inFlight;
}

/** Test hook: forget the shared state between test cases. */
export function __resetRefreshCoordinatorForTests(): void {
  inFlight = null;
  lastRefresh = null;
  listeners.clear();
}
