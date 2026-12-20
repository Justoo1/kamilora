"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { useRouter } from "next/navigation";
import { apiClient, API_BASE } from "@/lib/api-client";
import { authStore } from "@/store/auth-store";
import { getDeviceId } from "@/lib/device-id";
import { loginPathForCurrentPage } from "@/lib/login-redirect";
import { OFFICE_ONLY_EVENT } from "@/lib/remote-access";
import { SCHOOL_STATE_EVENT, type SchoolStatus } from "@/lib/tenants";
import {
  broadcastLogout,
  onAuthBroadcast,
  refreshSession,
  type RefreshOutcome,
} from "@/lib/refresh-coordinator";
import {
  claimLimitSignOut,
  lastActivity,
  markActivity,
  noteSignedOut,
  resetActivity,
  sessionEndFromToken,
  startIdleTracking,
} from "@/lib/idle-tracker";
import { hasUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  readProfile,
  signOutDevice,
  unlockWithPin,
  wipeDevice,
  WARN_PIN_TRIES_LEFT,
  type DeviceProfile,
} from "@/lib/offline/device";
import { lockDevice } from "@/lib/offline/session";

// ── Types ─────────────────────────────────────────────────────────────────────

export type UserGroup = {
  id: string;
  name: string;
  app_name: string;
  permissions: string[];
};

export type SessionUser = {
  id: string;
  email: string;
  full_name: string | null;
  is_admin: boolean;
  active: boolean;
  email_verified: boolean;
  is_locked: boolean;
  last_login: string | null;
  profile: {
    id: string;
    full_name: string | null;
    picture: string | null;
  } | null;
  groups: UserGroup[];
  /** Ids of the groups in `groups` held only as companions of a module the
   *  user was granted (backend user_groups.granted_via). They open that
   *  module's screens; the launcher shows no card for them. */
  companion_group_ids?: string[];
  partner: { id: string; name: string } | null;
  /** Apps this deployment's region exposes in the launcher; null = all apps. Applies to every user, including admins. */
  enabled_apps: string[] | null;
  /** Whether this deployment's region has the Procedures reviewer sign-off sub-feature on. Applies to every user, including admins. */
  feature_sop_reviewer_enabled: boolean;
  /** Session limits for this deployment (backend SESSION_* settings); 0 = off.
   *  Optional so an older backend that does not send them means "no limits". */
  session_idle_timeout_minutes?: number;
  session_idle_warning_seconds?: number;
  session_max_hours?: number;
  /** Sign-in IP list (Settings → Users); null/empty = anywhere. */
  allowed_ips?: string[] | null;
  /** Apps still open from outside `allowed_ips` (lib/remote-access.ts). */
  remote_apps?: string[] | null;
  /** This session is outside its IP list: only `remote_apps` answer. */
  off_network?: boolean;
  /** A family's sign-in to the school portal (backend api/v1/portal): it
   *  opens /portal only. Null/absent for staff. */
  portal_kind?: "guardian" | "student" | null;
  /** Runs the server: the operator console (backend api/v1/tenants). */
  is_operator?: boolean;
  /** The school's state: trial, read-only, switched off; a support session
   *  (lib/tenants.ts). Null for an account with no company. */
  school?: SchoolStatus | null;
};

/** The countdown before a session limit signs the user out. */
type LimitWarning = { kind: "idle" | "max_age"; secondsLeft: number };

// Activity is reported to the server (POST /auth/activity) at most this often.
const ACTIVITY_PING_MS = 60_000;

/** The person working with no connection on a device they set up for it
 *  (lib/offline): known from the device, not from the server. */
export type OfflineUser = { id: string; name: string };

type AuthState =
  | { status: "loading" }
  | { status: "unauthenticated" }
  | { status: "authenticated"; user: SessionUser; accessToken: string }
  /** No connection; the device was unlocked with its PIN. Only the offline
   *  pages work (app/(dashboard)/offline). */
  | { status: "offline"; user: OfflineUser };

export type LoginResult =
  | { type: "success" }
  /** Password accepted; a one-time code was emailed (LOGIN_OTP_ENABLED). */
  | {
      type: "otp_required";
      challengeId: string;
      emailHint: string;
      expiresIn: number;
      resendIn: number;
    }
  | { type: "error"; message: string };

export type OtpConfirmResult =
  | { type: "success" }
  | {
      type: "error";
      /** otp_invalid (retry) | otp_expired | otp_attempts_exceeded (start over) | other */
      code: string | null;
      message: string;
      attemptsLeft: number | null;
    };

export type OtpResendResult =
  | { type: "success"; expiresIn: number; resendIn: number }
  | { type: "error"; code: string | null; message: string; retryAfter: number | null };

type AuthContextValue = {
  state: AuthState;
  login: (email: string, password: string) => Promise<LoginResult>;
  /** Step 2 of an OTP login: exchange the emailed code for a session.
   *  `trustDevice` asks the server to remember this browser (HttpOnly cookie)
   *  so its next logins skip the code. */
  confirmOtp: (
    challengeId: string,
    code: string,
    trustDevice?: boolean,
  ) => Promise<OtpConfirmResult>;
  resendOtp: (challengeId: string) => Promise<OtpResendResult>;
  loginWithSSO: () => void;
  /** Start a session from a token the server already issued (a family
   *  accepting their portal invitation). False when /users/me fails. */
  startSession: (data: { access_token: string }) => Promise<boolean>;
  logout: () => Promise<void>;
  /** Re-fetch /users/me and merge into state — call after profile/avatar edits
   * so the topbar reflects changes without a full page reload. */
  refreshUser: () => Promise<void>;
  /** Offline: the server answers again but the session has ended, so what
   *  is waiting can be sent only after signing in. */
  offlineSignInNeeded: boolean;
  /** Offline: lock the device (back to the PIN screen). */
  lockOffline: () => void;
};

// ── Context ───────────────────────────────────────────────────────────────────

const AuthContext = createContext<AuthContextValue | null>(null);

// ── Helpers ───────────────────────────────────────────────────────────────────

function setSessionCookie() {
  document.cookie = "kamilora_session=1; path=/; SameSite=Lax; max-age=604800";
}

function clearSessionCookie() {
  document.cookie = "kamilora_session=; path=/; max-age=0";
}

/** Decode JWT payload without a library. Returns exp (Unix timestamp) or null. */
function getTokenExpiry(token: string): number | null {
  try {
    const payload = JSON.parse(atob(token.split(".")[1]));
    return typeof payload.exp === "number" ? payload.exp : null;
  } catch {
    return null;
  }
}

// ── Refresh result type ──────────────────────────────────────────────────────

// ok | revoked (kicked by another login) | expired (inactivity timeout) |
// transient (429 / 5xx / network — retry, NOT logged out) | failed.
type RefreshResult = RefreshOutcome;

/** Why an end-of-session modal is showing. `revoked` = another login kicked
 *  this session (offer reclaim); `expired` = natural inactivity timeout (just
 *  log in again). */
type SessionEndReason = "revoked" | "expired";

// ── Provider ──────────────────────────────────────────────────────────────────

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [state, setState] = useState<AuthState>({ status: "loading" });
  const [sessionEnd, setSessionEnd] = useState<SessionEndReason | null>(null);
  // Page load couldn't reach the server even after retrying. The session may
  // be perfectly valid, so this shows a "retrying" screen instead of /login.
  const [bootUnreachable, setBootUnreachable] = useState(false);
  // This device's offline profile, when the server can't be reached.
  const [offlineProfile, setOfflineProfile] = useState<DeviceProfile | null>(null);
  const [offlineSignInNeeded, setOfflineSignInNeeded] = useState(false);
  const [deviceWiped, setDeviceWiped] = useState(false);
  const sessionEndRef = useRef<SessionEndReason | null>(null);
  const [limitWarning, setLimitWarning] = useState<LimitWarning | null>(null);
  // The 24-hour notice can be dismissed; it cannot be extended.
  const maxWarningDismissedRef = useRef(false);
  // Set by the first limit sign-out of a session: the clock can tick again
  // before React has re-rendered the signed-out state.
  const limitSignedOutRef = useRef(false);
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const ownSessionEventIdRef = useRef<string | null>(null);
  const stateRef = useRef(state);
  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const setAccessToken = useCallback(
    (token: string | null) => authStore.getState().setAccessToken(token),
    [],
  );

  // ── Fetch user profile ─────────────────────────────────────────────────────

  const fetchUser = useCallback(async (): Promise<SessionUser | null> => {
    try {
      return await apiClient.get<SessionUser>("/users/me");
    } catch {
      return null;
    }
  }, []);

  // A change on Settings → Technical → Session Management reaches an open tab
  // at its next renewal: re-read the limits then. Applied only when they
  // differ, so an ordinary renewal does not hand the countdown a new user.
  const syncSessionLimits = useCallback(async () => {
    const fresh = await fetchUser();
    if (!fresh) return;
    setState((prev) => {
      if (prev.status !== "authenticated") return prev;
      const { user } = prev;
      if (
        user.session_idle_timeout_minutes === fresh.session_idle_timeout_minutes &&
        user.session_idle_warning_seconds === fresh.session_idle_warning_seconds &&
        user.session_max_hours === fresh.session_max_hours
      ) {
        return prev;
      }
      return {
        ...prev,
        user: {
          ...user,
          session_idle_timeout_minutes: fresh.session_idle_timeout_minutes,
          session_idle_warning_seconds: fresh.session_idle_warning_seconds,
          session_max_hours: fresh.session_max_hours,
        },
      };
    });
  }, [fetchUser]);
  const syncSessionLimitsRef = useRef(syncSessionLimits);
  useEffect(() => {
    syncSessionLimitsRef.current = syncSessionLimits;
  }, [syncSessionLimits]);

  // ── Silent refresh ─────────────────────────────────────────────────────────

  // Goes through the cross-tab coordinator: one refresh at a time across all
  // tabs, never throws, and classifies the outcome (see refresh-coordinator).
  const silentRefresh = useCallback(async (): Promise<RefreshResult> => {
    const result = await refreshSession();
    if (result.outcome === "ok") setAccessToken(result.token);
    return result;
  }, [setAccessToken]);

  // Refresh with bounded backoff on transient (429/5xx/network) outcomes, so a
  // momentary blip never forces the user back to the login screen.
  // Defaults span ~15s (1+2+4+8) — longer than a rate-limit window's worth of
  // patience used to be (2.4s against a 60s window, which turned a burst of
  // reloads into a sign-out).
  const refreshWithRetry = useCallback(
    async (attempts = 5, baseDelayMs = 1000): Promise<RefreshResult> => {
      let result = await silentRefresh();
      for (let i = 1; i < attempts && result.outcome === "transient"; i++) {
        await new Promise((r) => setTimeout(r, baseDelayMs * 2 ** (i - 1)));
        result = await silentRefresh();
      }
      return result;
    },
    [silentRefresh],
  );

  // ── Mark the session as ended, recording why (shared helper) ──────────────

  const markSessionEnd = useCallback((reason: SessionEndReason) => {
    if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
    sessionEndRef.current = reason;
    setSessionEnd(reason);
  }, []);

  // ── Logout ────────────────────────────────────────────────────────────────

  // Drop this tab's session without telling the server — for when the server
  // already ended it (refused refresh) or a sibling tab signed out. Calling
  // /auth/logout here used to revoke the shared cookie and sign out every
  // other tab too, over what was often only a passing refresh hiccup.
  // `returnHere`: the session ended under the user (not a Log out), so signing
  // back in continues on this page.
  const endSessionLocally = useCallback((returnHere = false) => {
    if (sessionEndRef.current) return; // Don't redirect while an end-of-session modal is showing
    lockDevice();
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
    setLimitWarning(null);
    setAccessToken(null);
    clearSessionCookie();
    setState({ status: "unauthenticated" });
    router.replace(returnHere ? loginPathForCurrentPage() : "/login");
  }, [router, setAccessToken]);

  // A session limit was reached (idle, or the maximum since sign-in): sign out
  // to the login page, which says why, rather than leave the page showing
  // under a modal on an unattended screen. `toldServer`: the server already
  // ended it (a refused refresh), so there is nothing to revoke.
  const signOutForLimit = useCallback(
    (kind: "idle" | "max_age", toldServer = false) => {
      if (sessionEndRef.current || limitSignedOutRef.current) return;
      const current = stateRef.current;
      if (current.status !== "authenticated") return;
      limitSignedOutRef.current = true;
      if (!toldServer && claimLimitSignOut()) {
        apiClient.post("/auth/logout", { reason: kind }).catch(() => {});
      }
      noteSignedOut(
        kind === "idle"
          ? { reason: "idle", minutes: current.user.session_idle_timeout_minutes }
          : { reason: "max_age", hours: current.user.session_max_hours },
      );
      broadcastLogout();
      endSessionLocally(true);
    },
    [endSessionLocally],
  );
  const signOutForLimitRef = useRef(signOutForLimit);
  useEffect(() => {
    signOutForLimitRef.current = signOutForLimit;
  }, [signOutForLimit]);

  // The user clicked Log out: revoke on the server and take every tab along.
  const handleLogout = useCallback(async () => {
    if (sessionEndRef.current) return;
    // The downloaded School data goes; changes not yet sent stay, encrypted.
    void signOutDevice();
    apiClient.post("/auth/logout", {}).catch(() => {});
    broadcastLogout();
    endSessionLocally();
  }, [endSessionLocally]);

  // ── Schedule proactive token refresh ──────────────────────────────────────

  const endSessionLocallyRef = useRef(endSessionLocally);
  useEffect(() => {
    endSessionLocallyRef.current = endSessionLocally;
  }, [endSessionLocally]);

  const scheduleRefreshRef = useRef<(token: string) => void>(() => {});

  const scheduleRefresh = useCallback(
    (token: string) => {
      if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);

      const exp = getTokenExpiry(token);
      if (!exp) return;

      const msUntilRefresh = exp * 1000 - Date.now() - 60_000;

      const doRefreshAndReschedule = async () => {
        // Signed out meanwhile (a session limit, a sibling tab): nothing to renew.
        if (stateRef.current.status !== "authenticated" || sessionEndRef.current) return;
        const result = await silentRefresh();
        if (result.outcome === "ok") {
          scheduleRefreshRef.current(result.token);
          setState((prev) =>
            prev.status === "authenticated"
              ? { ...prev, accessToken: result.token }
              : prev,
          );
          void syncSessionLimitsRef.current();
        } else if (result.outcome === "revoked") {
          markSessionEnd("revoked");
        } else if (result.outcome === "expired") {
          markSessionEnd("expired");
        } else if (result.outcome === "idle" || result.outcome === "max_age") {
          signOutForLimitRef.current(result.outcome, true);
        } else if (result.outcome === "transient") {
          // Rate-limit / server blip — the current access token is still valid
          // (we refresh ~60s before expiry). Keep the user logged in and retry
          // shortly instead of bouncing them to /login.
          if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
          refreshTimerRef.current = setTimeout(doRefreshAndReschedule, 15_000);
        } else if (!sessionEndRef.current) {
          if (result.outcome === "inactive") void wipeDevice();
          endSessionLocallyRef.current(true);
        }
      };

      if (msUntilRefresh <= 0) {
        doRefreshAndReschedule();
        return;
      }

      refreshTimerRef.current = setTimeout(
        doRefreshAndReschedule,
        msUntilRefresh,
      );
    },
    [silentRefresh, markSessionEnd],
  );

  useEffect(() => {
    scheduleRefreshRef.current = scheduleRefresh;
  }, [scheduleRefresh]);

  // ── Bootstrap ─────────────────────────────────────────────────────────────

  const bootstrap = useCallback(async () => {
    setBootUnreachable(false);
    // A device set up for offline use, with the browser saying there is no
    // connection, goes straight to its PIN instead of ~15 s of retries.
    const deviceProfile = await readProfile();
    const knownOffline =
      deviceProfile !== null && typeof navigator !== "undefined" && navigator.onLine === false;
    // Retry transient (429/5xx/network) failures with backoff so a blip on a
    // fresh page load doesn't immediately bounce an authenticated user to /login.
    const result = await refreshWithRetry(knownOffline ? 1 : 5);

    if (result.outcome === "transient") {
      // Still couldn't reach the server. Stay in "loading" behind a retry
      // screen — sending a possibly-valid session to /login is what lost
      // people their work. A device set up for offline use offers its PIN.
      setOfflineProfile(deviceProfile);
      setBootUnreachable(true);
      return;
    }
    setOfflineProfile(null);
    if (result.outcome === "inactive") void wipeDevice();

    if (result.outcome === "idle" || result.outcome === "max_age") {
      noteSignedOut({ reason: result.outcome });
    }
    if (result.outcome !== "ok") {
      // The cookie was missing, lapsed, revoked or refused: send the user to
      // /login. The "Session disconnected" modal is reserved for live
      // SSE-driven kicks of an actively-authenticated tab, not for stale
      // cookies on a fresh visit.
      setAccessToken(null);
      clearSessionCookie();
      setState({ status: "unauthenticated" });
      return;
    }

    const user = await fetchUser();
    if (user) {
      setState({ status: "authenticated", user, accessToken: result.token });
      scheduleRefresh(result.token);
      setSessionCookie();
    } else {
      setAccessToken(null);
      clearSessionCookie();
      setState({ status: "unauthenticated" });
    }
  }, [refreshWithRetry, fetchUser, scheduleRefresh, setAccessToken]);

  useEffect(() => {
    bootstrap();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ── Working with no connection ────────────────────────────────────────────

  const enterOffline = useCallback(
    (profile: DeviceProfile) => {
      setBootUnreachable(false);
      setOfflineSignInNeeded(false);
      setState({ status: "offline", user: { id: profile.userId, name: profile.userName } });
      if (!window.location.pathname.startsWith("/offline")) router.replace("/offline");
    },
    [router],
  );

  const lockOffline = useCallback(() => {
    lockDevice();
    void readProfile().then((profile) => {
      setOfflineProfile(profile);
      setState({ status: "loading" });
      setBootUnreachable(true);
    });
  }, []);

  // Offline: watch for the server. A live session takes the app back online
  // where it is (the queue is then sent); an ended one asks to sign in, but
  // never pulls the person off a register they are taking.
  useEffect(() => {
    if (state.status !== "offline") return;
    let stopped = false;
    const tryServer = async () => {
      if (typeof navigator !== "undefined" && navigator.onLine === false) return;
      const result = await refreshSession();
      if (stopped) return;
      if (result.outcome === "ok") {
        setAccessToken(result.token);
        const user = await fetchUser();
        if (stopped || !user) return;
        setOfflineSignInNeeded(false);
        setState({ status: "authenticated", user, accessToken: result.token });
        scheduleRefreshRef.current(result.token);
        setSessionCookie();
      } else if (result.outcome === "inactive") {
        await wipeDevice();
        setState({ status: "unauthenticated" });
        router.replace("/login");
      } else if (result.outcome !== "transient") {
        setOfflineSignInNeeded(true);
      }
    };
    const interval = setInterval(tryServer, 30_000);
    window.addEventListener("online", tryServer);
    return () => {
      stopped = true;
      clearInterval(interval);
      window.removeEventListener("online", tryServer);
    };
  }, [state.status, fetchUser, router, setAccessToken]);

  // ── Session ended under a request (api-client) ────────────────────────────
  // Fired only when a refresh was definitively refused — never for a 429, 5xx
  // or network blip, which just fail the one request.

  useEffect(() => {
    function onSessionEnded(ev: Event) {
      if (stateRef.current.status !== "authenticated") return;
      const reason = (ev as CustomEvent<{ reason?: string }>).detail?.reason;
      if (reason === "revoked") markSessionEnd("revoked");
      else if (reason === "expired") markSessionEnd("expired");
      else if (reason === "idle" || reason === "max_age") signOutForLimit(reason, true);
      else {
        if (reason === "inactive") void wipeDevice();
        endSessionLocally(true);
      }
    }
    window.addEventListener("auth:session-ended", onSessionEnded);
    return () => window.removeEventListener("auth:session-ended", onSessionEnded);
  }, [endSessionLocally, markSessionEnd, signOutForLimit]);

  // ── Sibling tabs ──────────────────────────────────────────────────────────
  // A sibling's refresh hands this tab the new token (so its own timer moves
  // out instead of rotating again); a sibling's logout signs this tab out.

  useEffect(() => {
    return onAuthBroadcast((msg) => {
      if (stateRef.current.status !== "authenticated") return;
      if (msg.type === "refreshed") {
        scheduleRefreshRef.current(msg.token);
        setState((prev) =>
          prev.status === "authenticated" ? { ...prev, accessToken: msg.token } : prev,
        );
        void syncSessionLimitsRef.current();
      } else if (msg.type === "logout") {
        endSessionLocally();
      }
    });
  }, [endSessionLocally]);

  // ── Session event stream ──────────────────────────────────────────────────

  useEffect(() => {
    if (state.status !== "authenticated") return;

    const es = new EventSource(`${API_BASE}/auth/events/stream`, {
      withCredentials: true,
    });
    eventSourceRef.current = es;

    const onRevoked = (ev: MessageEvent) => {
      let reason: string = "new_login";
      try {
        const payload = JSON.parse(ev.data);
        const incomingId =
          typeof payload?.new_session_event_id === "string"
            ? payload.new_session_event_id
            : null;
        if (typeof payload?.reason === "string") {
          reason = payload.reason;
        }
        // Suppress our own echo when the published id matches the one we
        // stored from our own login/reclaim response.
        if (incomingId && ownSessionEventIdRef.current === incomingId) {
          return;
        }
        // This channel is per-USER, not per-device — every open tab of
        // every device for this user receives every event. Only react if
        // THIS device's tokens were actually revoked; a sibling tab on an
        // untouched device must stay silent.
        const revokedDeviceIds = Array.isArray(payload?.revoked_device_ids)
          ? payload.revoked_device_ids
          : null;
        if (revokedDeviceIds && !revokedDeviceIds.includes(getDeviceId())) {
          return;
        }
      } catch {
        // Malformed payload — surface the modal anyway as a safe default.
      }
      es.close();
      eventSourceRef.current = null;
      if (reason === "reclaim") {
        // The OTHER tab clicked "Stay here" and reclaimed. We are the loser.
        // Silently sign this tab out — no reclaim option, no ping-pong.
        endSessionLocallyRef.current(true);
        return;
      }
      // Normal kick from another login — offer the user the reclaim modal.
      markSessionEnd("revoked");
    };
    es.addEventListener("session_revoked", onRevoked as EventListener);

    es.onerror = () => {
      // Network blip or backend restart. EventSource retries on its own.
      // Do NOT show the modal here — only an explicit session_revoked event
      // should trigger it.
    };

    return () => {
      es.removeEventListener("session_revoked", onRevoked as EventListener);
      es.close();
      eventSourceRef.current = null;
    };
  }, [state.status, markSessionEnd]);

  // ── Proactive session check on tab focus ──────────────────────────────────
  // Reads auth status via stateRef (not the closed-over `state`) so this
  // listener never needs to be torn down and re-attached as status changes —
  // resubscribing on every status change left a real gap where a
  // visibilitychange firing between a state commit and the effect re-running
  // would hit a stale listener and be silently dropped.

  useEffect(() => {
    function onVisibilityChange() {
      if (
        document.visibilityState === "visible" &&
        !sessionEndRef.current &&
        stateRef.current.status === "authenticated"
      ) {
        silentRefresh().then((result) => {
          if (result.outcome === "ok") {
            scheduleRefreshRef.current(result.token);
            setState((prev) =>
              prev.status === "authenticated"
                ? { ...prev, accessToken: result.token }
                : prev,
            );
          } else if (result.outcome === "revoked") {
            markSessionEnd("revoked");
          } else if (result.outcome === "expired") {
            markSessionEnd("expired");
          } else if (result.outcome === "idle" || result.outcome === "max_age") {
            signOutForLimitRef.current(result.outcome, true);
          }
        });
      }
    }
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () =>
      document.removeEventListener("visibilitychange", onVisibilityChange);
  }, [silentRefresh, markSessionEnd]);

  // ── Session limits: idle timeout and maximum session length ─────────────
  // Once a second: the countdown, the sign-out at the limit, and the activity
  // report to the server, which enforces the same limits on refresh. Hidden
  // tabs are throttled by the browser, so the check also runs the moment the
  // tab is shown again, before any input there can count as activity.

  const sessionUser = state.status === "authenticated" ? state.user : null;
  useEffect(() => {
    if (!sessionUser) return;
    const idleMs = (sessionUser.session_idle_timeout_minutes ?? 0) * 60_000;
    const warningMs = (sessionUser.session_idle_warning_seconds ?? 60) * 1000;
    const stopTracking = startIdleTracking();
    let lastPingAt = Date.now();
    let lastReported = lastActivity();

    const tick = () => {
      if (sessionEndRef.current || stateRef.current.status !== "authenticated") return;
      const now = Date.now();

      const sessionEnd = sessionEndFromToken(authStore.getState().accessToken);
      if (sessionEnd !== null) {
        const left = sessionEnd - now;
        if (left <= 0) {
          signOutForLimitRef.current("max_age");
          return;
        }
        if (left <= warningMs && !maxWarningDismissedRef.current) {
          setLimitWarning({ kind: "max_age", secondsLeft: Math.ceil(left / 1000) });
          return;
        }
      }

      if (idleMs <= 0) {
        setLimitWarning((prev) => (prev?.kind === "idle" ? null : prev));
        return;
      }
      const active = lastActivity();
      const left = active + idleMs - now;
      if (left <= 0) {
        signOutForLimitRef.current("idle");
        return;
      }
      if (left <= warningMs) {
        setLimitWarning({ kind: "idle", secondsLeft: Math.ceil(left / 1000) });
      } else {
        setLimitWarning((prev) => (prev?.kind === "idle" ? null : prev));
      }
      if (active > lastReported && now - lastPingAt >= ACTIVITY_PING_MS) {
        lastPingAt = now;
        lastReported = active;
        apiClient.post("/auth/activity", {}).catch(() => {});
      }
    };

    tick();
    const interval = setInterval(tick, 1000);
    const onVisible = () => {
      if (document.visibilityState === "visible") tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopTracking();
      clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [sessionUser]);

  const stayActive = useCallback(() => {
    markActivity();
    setLimitWarning(null);
  }, []);

  const dismissMaxWarning = useCallback(() => {
    maxWarningDismissedRef.current = true;
    setLimitWarning(null);
  }, []);

  // ── Cleanup timer on unmount ──────────────────────────────────────────────

  useEffect(() => {
    return () => {
      if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
    };
  }, []);

  // ── Login ─────────────────────────────────────────────────────────────────

  // Shared tail of every successful login (direct, or after the OTP step):
  // hold the token, load the user, start the refresh timer.
  const completeLogin = useCallback(
    async (data: {
      access_token: string;
      new_session_event_id?: string | null;
    }): Promise<boolean> => {
      const accessToken = data.access_token;
      setAccessToken(accessToken);
      ownSessionEventIdRef.current =
        typeof data.new_session_event_id === "string"
          ? data.new_session_event_id
          : null;
      sessionEndRef.current = null;
      setSessionEnd(null);
      resetActivity();
      maxWarningDismissedRef.current = false;
      limitSignedOutRef.current = false;

      const user = await fetchUser();
      if (!user) return false;

      setState({ status: "authenticated", user, accessToken });
      scheduleRefresh(accessToken);
      setSessionCookie();
      return true;
    },
    [fetchUser, scheduleRefresh, setAccessToken],
  );

  const login = useCallback(
    async (email: string, password: string): Promise<LoginResult> => {
      try {
        const body = new URLSearchParams({ username: email, password });
        const res = await fetch(`${API_BASE}/auth/token`, {
          method: "POST",
          headers: {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Device-Id": getDeviceId(),
          },
          credentials: "include",
          body: body.toString(),
        });

        if (!res.ok) {
          const data = await res.json().catch(() => null);
          // Backend custom handler returns { code, message }; FastAPI default returns { detail }.
          const serverMsg: string | undefined =
            data?.message ?? (typeof data?.detail === "string" ? data.detail : undefined);
          const message =
            res.status === 401
              ? "Invalid email or password."
              : res.status === 429
                ? "Too many sign-in attempts. Please wait a minute and try again."
                : (serverMsg ?? "An unexpected error occurred.");
          return { type: "error", message };
        }

        const data = await res.json();

        // 202: password accepted, a code was emailed — the session comes from
        // confirmOtp().
        if (res.status === 202 && data?.otp_required) {
          return {
            type: "otp_required",
            challengeId: String(data.challenge_id),
            emailHint: String(data.email_hint ?? ""),
            expiresIn: Number(data.expires_in ?? 300),
            resendIn: Number(data.resend_in ?? 30),
          };
        }

        if (!(await completeLogin(data))) {
          return { type: "error", message: "Failed to load user profile." };
        }
        return { type: "success" };
      } catch {
        return {
          type: "error",
          message: "Unable to reach the server. Please try again.",
        };
      }
    },
    [completeLogin],
  );

  const confirmOtp = useCallback(
    async (
      challengeId: string,
      code: string,
      trustDevice = false,
    ): Promise<OtpConfirmResult> => {
      try {
        const res = await fetch(`${API_BASE}/auth/confirm-2fa`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Device-Id": getDeviceId(),
          },
          credentials: "include",
          // credentials: "include" (above) is what lets the browser keep the
          // HttpOnly kamilora_trusted_device cookie this may set, and send it back
          // on the next /auth/token so a trusted browser skips the code.
          body: JSON.stringify({
            challenge_id: challengeId,
            otp: code,
            trust_device: trustDevice,
          }),
        });
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const attemptsLeft = data?.details?.attempts_left;
          return {
            type: "error",
            code: typeof data?.code === "string" ? data.code : null,
            message:
              res.status === 429
                ? "Too many attempts. Please wait a minute and try again."
                : (data?.message ?? "Verification failed. Please try again."),
            attemptsLeft: typeof attemptsLeft === "number" ? attemptsLeft : null,
          };
        }
        if (!(await completeLogin(data))) {
          return {
            type: "error",
            code: null,
            message: "Failed to load user profile.",
            attemptsLeft: null,
          };
        }
        return { type: "success" };
      } catch {
        return {
          type: "error",
          code: "network",
          message: "Unable to reach the server. Please try again.",
          attemptsLeft: null,
        };
      }
    },
    [completeLogin],
  );

  const resendOtp = useCallback(
    async (challengeId: string): Promise<OtpResendResult> => {
      try {
        const res = await fetch(`${API_BASE}/auth/resend-2fa-otp`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ challenge_id: challengeId }),
        });
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          const retryAfter = data?.details?.retry_after;
          return {
            type: "error",
            code: typeof data?.code === "string" ? data.code : null,
            message: data?.message ?? "Couldn't send a new code.",
            retryAfter: typeof retryAfter === "number" ? retryAfter : null,
          };
        }
        return {
          type: "success",
          expiresIn: Number(data?.expires_in ?? 300),
          resendIn: Number(data?.resend_in ?? 30),
        };
      } catch {
        return {
          type: "error",
          code: "network",
          message: "Unable to reach the server. Please try again.",
          retryAfter: null,
        };
      }
    },
    [],
  );

  // ── SSO login ─────────────────────────────────────────────────────────────

  const loginWithSSO = useCallback(() => {
    window.location.href = `${API_BASE}/auth/sso/microsoft`;
  }, []);

  // ── Handle session-revoked connect ────────────────────────────────────────

  const handleReclaimSession = useCallback(async () => {
    try {
      const data = await apiClient.post<{
        access_token: string;
        new_session_event_id?: string | null;
      }>("/auth/reclaim", {});
      // Success — we have the account back.
      setAccessToken(data.access_token);
      ownSessionEventIdRef.current =
        typeof data.new_session_event_id === "string"
          ? data.new_session_event_id
          : null;
      sessionEndRef.current = null;
      setSessionEnd(null);
      // Reschedule proactive refresh against the fresh token
      scheduleRefreshRef.current(data.access_token);
    } catch {
      // Access token expired or other failure — fall back to the previous
      // behaviour: clear state and send the user to /login.
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
      if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
      setAccessToken(null);
      clearSessionCookie();
      sessionEndRef.current = null;
      setSessionEnd(null);
      setState({ status: "unauthenticated" });
      router.replace(loginPathForCurrentPage());
    }
  }, [router, setAccessToken]);

  // ── Handle session-expired dismissal ──────────────────────────────────────
  // The timeout modal has nothing to reclaim — clear state and send the user to
  // /login. Done inline (not via handleLogout) because handleLogout bails out
  // while an end-of-session modal is up.

  const dismissExpired = useCallback(() => {
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    if (refreshTimerRef.current) clearTimeout(refreshTimerRef.current);
    setAccessToken(null);
    clearSessionCookie();
    sessionEndRef.current = null;
    setSessionEnd(null);
    setState({ status: "unauthenticated" });
    router.replace(loginPathForCurrentPage());
  }, [router, setAccessToken]);

  const refreshUser = useCallback(async () => {
    const user = await fetchUser();
    if (user) {
      setState((prev) => (prev.status === "authenticated" ? { ...prev, user } : prev));
    }
  }, [fetchUser]);

  // The server refused a request as office-only: this session has left the
  // office since /users/me was read. Re-read it (once, however many requests
  // were refused together) so the page shows the office-only notice.
  const officeCheckAtRef = useRef(0);
  useEffect(() => {
    function onOfficeOnly() {
      if (stateRef.current.status !== "authenticated") return;
      const now = Date.now();
      if (now - officeCheckAtRef.current < 10_000) return;
      officeCheckAtRef.current = now;
      void refreshUser();
    }
    window.addEventListener(OFFICE_ONLY_EVENT, onOfficeOnly);
    // The same for the school's state (lib/tenants.ts): it became read-only
    // or was switched off since /users/me was read.
    window.addEventListener(SCHOOL_STATE_EVENT, onOfficeOnly);
    return () => {
      window.removeEventListener(OFFICE_ONLY_EVENT, onOfficeOnly);
      window.removeEventListener(SCHOOL_STATE_EVENT, onOfficeOnly);
    };
  }, [refreshUser]);

  // ── Context value ─────────────────────────────────────────────────────────

  return (
    <AuthContext.Provider
      value={{
        state,
        login,
        confirmOtp,
        resendOtp,
        loginWithSSO,
        startSession: completeLogin,
        logout: handleLogout,
        refreshUser,
        offlineSignInNeeded,
        lockOffline,
      }}
    >
      {children}
      {bootUnreachable &&
        (offlineProfile ? (
          <OfflineUnlock
            profile={offlineProfile}
            onUnlocked={enterOffline}
            onWiped={() => {
              setOfflineProfile(null);
              setDeviceWiped(true);
            }}
            onRetry={bootstrap}
          />
        ) : (
          <ServerUnreachable onRetry={bootstrap} deviceWiped={deviceWiped} />
        ))}
      {limitWarning && !sessionEnd && (
        <SessionLimitWarning
          warning={limitWarning}
          unsaved={hasUnsavedChanges()}
          onStay={stayActive}
          onDismiss={dismissMaxWarning}
          onSignOut={() =>
            limitWarning.kind === "idle" ? handleLogout() : signOutForLimit("max_age")
          }
        />
      )}
      {sessionEnd && (
        <SessionEndModal
          reason={sessionEnd}
          onConfirm={sessionEnd === "revoked" ? handleReclaimSession : dismissExpired}
          onDismiss={sessionEnd === "revoked" ? handleReclaimSession : dismissExpired}
        />
      )}
    </AuthContext.Provider>
  );
}

// ── Session limit countdown ────────────────────────────────────────────────
// Shown SESSION_IDLE_WARNING_SECONDS before a limit. Idle: any input closes it
// (it is activity) and "Stay signed in" does too. The maximum since sign-in
// cannot be extended, so that one only informs.

function formatCountdown(seconds: number): string {
  const s = Math.max(0, seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function SessionLimitWarning({
  warning,
  unsaved,
  onStay,
  onDismiss,
  onSignOut,
}: {
  warning: LimitWarning;
  unsaved: boolean;
  onStay: () => void;
  onDismiss: () => void;
  onSignOut: () => void;
}) {
  const idle = warning.kind === "idle";
  const countdown = formatCountdown(warning.secondsLeft);
  return (
    <div className="fixed inset-0 z-[9998] flex items-center justify-center bg-background/80 p-4 backdrop-blur-sm">
      <div
        role="alertdialog"
        aria-labelledby="session-limit-title"
        aria-describedby="session-limit-body"
        className="w-full max-w-sm rounded-2xl border border-border bg-card p-6 text-center shadow-2xl"
      >
        <h2 id="session-limit-title" className="text-base font-semibold text-foreground">
          {idle ? "Are you still there?" : "Session ending"}
        </h2>
        <p id="session-limit-body" className="mt-2 text-sm text-muted-foreground">
          {idle ? (
            <>
              You&apos;ll be signed out in{" "}
              <span className="font-semibold tabular-nums text-foreground">{countdown}</span>.
            </>
          ) : (
            <>
              Your session ends in{" "}
              <span className="font-semibold tabular-nums text-foreground">{countdown}</span>.
              Sign in again to continue.
            </>
          )}
        </p>
        {unsaved && (
          <p className="mt-2 text-sm font-medium text-amber-600 dark:text-amber-400">
            This page has unsaved changes.
          </p>
        )}
        <div className="mt-5 flex gap-2">
          <button
            onClick={onSignOut}
            className="flex-1 rounded-lg border border-border px-4 py-2.5 text-sm font-medium text-foreground transition-colors hover:bg-muted"
          >
            Sign out
          </button>
          <button
            autoFocus
            onClick={idle ? onStay : onDismiss}
            className="flex-1 rounded-lg bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
          >
            {idle ? "Stay signed in" : "OK"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Server unreachable (page load) ────────────────────────────────────────────
// Page load couldn't refresh the session because the server didn't answer
// (or kept rate-limiting). That says nothing about the session itself, so the
// user is offered a retry rather than being sent to /login.

function ServerUnreachable({
  onRetry,
  deviceWiped = false,
}: {
  onRetry: () => Promise<void>;
  deviceWiped?: boolean;
}) {
  const [retrying, setRetrying] = useState(false);
  return (
    <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-background/80 p-4 backdrop-blur-sm">
      <div
        role="alertdialog"
        aria-labelledby="server-unreachable-title"
        className="w-full max-w-sm rounded-2xl border border-border bg-card p-6 text-center shadow-2xl"
      >
        <h2
          id="server-unreachable-title"
          className="text-base font-semibold text-foreground"
        >
          Can&apos;t reach the server
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Your session is still saved. Check your connection, then try again.
        </p>
        {deviceWiped && (
          <p role="alert" className="mt-2 text-sm font-medium text-destructive">
            The PIN was entered wrongly ten times, so everything this device kept for offline
            use has been deleted.
          </p>
        )}
        <button
          onClick={async () => {
            setRetrying(true);
            await onRetry();
            setRetrying(false);
          }}
          disabled={retrying}
          className="mt-5 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-60"
        >
          {retrying && (
            <span className="size-4 animate-spin rounded-full border-2 border-primary-foreground/30 border-t-primary-foreground" />
          )}
          {retrying ? "Retrying…" : "Try again"}
        </button>
      </div>
    </div>
  );
}

// ── Unlock for offline use (page load, no server) ─────────────────────────────
// The server can't be reached and this device was set up for working with
// no connection: its PIN opens the registers, score sheets and School data
// it keeps. Ten wrong PINs in a row delete them (lib/offline/device.ts).

function OfflineUnlock({
  profile,
  onUnlocked,
  onWiped,
  onRetry,
}: {
  profile: DeviceProfile;
  onUnlocked: (profile: DeviceProfile) => void;
  onWiped: () => void;
  onRetry: () => Promise<void>;
}) {
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function unlock(e: React.FormEvent) {
    e.preventDefault();
    if (!pin) {
      setError("PIN is required.");
      return;
    }
    setBusy(true);
    setError(null);
    const result = await unlockWithPin(pin);
    setBusy(false);
    setPin("");
    if (result.ok) {
      onUnlocked(result.profile);
    } else if (result.reason === "wrong") {
      setError(
        result.triesLeft <= WARN_PIN_TRIES_LEFT
          ? `Wrong PIN. ${result.triesLeft} ${result.triesLeft === 1 ? "try" : "tries"} left before everything on this device is deleted.`
          : "Wrong PIN.",
      );
    } else {
      onWiped();
    }
  }

  return (
    <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-background/80 p-4 backdrop-blur-sm">
      <form
        role="dialog"
        aria-labelledby="offline-unlock-title"
        onSubmit={unlock}
        className="w-full max-w-sm rounded-2xl border border-border bg-card p-6 shadow-2xl"
      >
        <h2 id="offline-unlock-title" className="text-base font-semibold text-foreground">
          No connection
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Enter this device&apos;s PIN to work offline as{" "}
          <span className="font-medium text-foreground">{profile.userName}</span>: registers,
          score entry and School records.
        </p>
        <label htmlFor="offline-pin" className="mt-4 block text-sm font-medium text-foreground">
          PIN
        </label>
        <input
          id="offline-pin"
          type="password"
          autoComplete="current-password"
          autoFocus
          maxLength={128}
          value={pin}
          onChange={(e) => {
            setPin(e.target.value);
            setError(null);
          }}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "offline-pin-error" : undefined}
          className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground"
        />
        {error && (
          <p id="offline-pin-error" role="alert" className="mt-2 text-sm text-destructive">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="mt-4 inline-flex w-full items-center justify-center rounded-lg bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-60"
        >
          {busy ? "Unlocking…" : "Work offline"}
        </button>
        <button
          type="button"
          disabled={retrying}
          onClick={async () => {
            setRetrying(true);
            await onRetry();
            setRetrying(false);
          }}
          className="mt-2 inline-flex w-full items-center justify-center rounded-lg border border-border px-4 py-2.5 text-sm font-medium text-foreground transition-colors hover:bg-muted disabled:opacity-60"
        >
          {retrying ? "Trying…" : "Try connecting again"}
        </button>
      </form>
    </div>
  );
}

// ── Session End Modal ─────────────────────────────────────────────────────────
// One modal, two reasons:
//   • "revoked" — another login kicked this session. Amber warning, explains the
//     single-session rule, primary action "Stay here" reclaims the account.
//   • "expired" — a natural inactivity timeout. Neutral clock, plain copy,
//     primary action "Log in" sends the user back to the login page. No reclaim,
//     so we never imply someone else accessed the account.

function SessionEndModal({
  reason,
  onConfirm,
  onDismiss,
}: {
  reason: SessionEndReason;
  onConfirm: () => void;
  onDismiss: () => void;
}) {
  const isRevoked = reason === "revoked";
  return (
    <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="relative w-full max-w-lg mx-4 rounded-2xl bg-white p-8 shadow-2xl dark:bg-zinc-900">
        {/* Close button */}
        <button
          onClick={onDismiss}
          className="absolute right-4 top-4 rounded-md p-1 text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-600 dark:hover:bg-zinc-800 dark:hover:text-zinc-300"
          aria-label="Close"
        >
          <svg
            className="h-5 w-5"
            fill="none"
            viewBox="0 0 24 24"
            strokeWidth={1.5}
            stroke="currentColor"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M6 18 18 6M6 6l12 12"
            />
          </svg>
        </button>

        {isRevoked ? (
          /* Warning icon — another device took over */
          <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-full bg-amber-100 dark:bg-amber-900/30">
            <svg
              className="h-8 w-8 text-amber-600 dark:text-amber-400"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={1.5}
              stroke="currentColor"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126Z"
              />
            </svg>
          </div>
        ) : (
          /* Neutral clock — routine inactivity timeout */
          <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-full bg-zinc-100 dark:bg-zinc-800">
            <svg
              className="h-8 w-8 text-zinc-500 dark:text-zinc-400"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={1.5}
              stroke="currentColor"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 6v6h4.5m4.5 0a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z"
              />
            </svg>
          </div>
        )}

        <h2 className="mb-3 text-center text-xl font-semibold text-zinc-900 dark:text-zinc-100">
          {isRevoked ? "Session disconnected" : "Session expired"}
        </h2>

        <div className="mb-6 space-y-3 text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
          {isRevoked ? (
            <>
              <p>
                Your account was just accessed from another browser or device.
                Only one active session is allowed per user.
              </p>
              <p>
                Click <strong>Stay here</strong> to keep this session and sign the
                other one out. If you don&apos;t recognize the new sign-in,
                update your password right after.
              </p>
            </>
          ) : (
            <p>Your session has expired. Please log in again to continue.</p>
          )}
        </div>

        <button
          onClick={onConfirm}
          className="w-full rounded-lg bg-primary px-4 py-3 text-sm font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2"
        >
          {isRevoked ? "Stay here" : "Log in"}
        </button>
      </div>
    </div>
  );
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
