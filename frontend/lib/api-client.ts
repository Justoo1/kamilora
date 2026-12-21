// Use the vanilla store (no React hooks) so this module is SSR-safe.
import { authStore } from "@/store/auth-store";
import { getDeviceId } from "@/lib/device-id";
import { refreshSession } from "@/lib/refresh-coordinator";
import {
  SUPPORT_HEADER,
  clearSupportSession,
  getSupportSession,
  supportTicketFor,
} from "@/lib/support-session";
import { holdActivity } from "@/lib/idle-tracker";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  code: string | null;
  /** Structured error payload beyond `message`/`code` (e.g. calendar conflict list). */
  details: unknown;
  constructor(
    message: string,
    status: number,
    code: string | null = null,
    details: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

// ── CSRF ──────────────────────────────────────────────────────────────────────

/** Methods that require a CSRF token (mirrors the backend _CSRF_SAFE_METHODS). */
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/**
 * Read the kamilora_csrf_token cookie that the backend sets (non-HttpOnly) after
 * login. The double-submit pattern requires us to echo it back as a header.
 */
function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null; // SSR guard
  const match = document.cookie.match(/(?:^|;\s*)kamilora_csrf_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

// ── Session end ───────────────────────────────────────────────────────────────

/** Ask AuthProvider to end the session for `reason` ("revoked" | "expired" |
 *  "idle" | "max_age" | "failed"). Only a refresh the server definitively
 *  refused gets here — a rate limit, server error or network blip never does. */
function signalSessionEnded(
  reason: "revoked" | "expired" | "idle" | "max_age" | "inactive" | "failed",
) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent("auth:session-ended", { detail: { reason } }));
}

/** The server refused a request because the user is outside the office
 *  network (lib/remote-access.ts); AuthProvider re-reads `/users/me` so the
 *  page shows the office-only notice. */
function noteOfficeOnly(code: string | null) {
  if (typeof window === "undefined") return;
  // A family's portal account the school switched off: signed out at once
  // (backend auth/remote_access.py, code account_inactive on any request).
  if (code === "account_inactive") {
    signalSessionEnded("inactive");
    return;
  }
  // A portal account reached a staff page: back to the portal.
  if (code === "portal_only") {
    if (!window.location.pathname.startsWith("/portal")) window.location.assign("/portal");
    return;
  }
  // An operator's support session in this tab ended (the school turned
  // support access off, or the ticket ran out): leave it, never the
  // operator's own sign-in (lib/support-session.ts).
  if (code === "support_ended" && getSupportSession()) {
    clearSupportSession();
    window.location.replace("/operator/support-ended");
    return;
  }
  // The school became read-only or was switched off, or its support access
  // ended (backend tenants/guard.py): re-read /users/me (lib/tenants.ts).
  if (code === "school_off" || code === "school_read_only" || code === "support_ended") {
    window.dispatchEvent(new CustomEvent("auth:school-state"));
    return;
  }
  if (code !== "office_network_only") return;
  window.dispatchEvent(new CustomEvent("auth:office-network-only"));
}

// ── Core fetch wrapper ────────────────────────────────────────────────────────

type FetchOptions = RequestInit & {
  /** Skip attaching the Authorization header (e.g. login endpoint) */
  skipAuth?: boolean;
  /** Internal flag — set to true when retrying after a token refresh */
  _isRetry?: boolean;
};

async function apiFetch<T>(path: string, options: FetchOptions = {}): Promise<T> {
  const { skipAuth, _isRetry, ...fetchOptions } = options;

  const headers = new Headers(fetchOptions.headers);
  headers.set("X-Device-Id", getDeviceId());

  // Attach Bearer token
  if (!skipAuth) {
    const token = authStore.getState().accessToken;
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    const ticket = supportTicketFor(path);
    if (ticket) headers.set(SUPPORT_HEADER, ticket);
  }

  // Attach CSRF token for all state-mutating requests.
  // The backend CSRFMiddleware expects the x-csrf-token header (ASGI lowercases
  // header names automatically). Using the canonical mixed-case form here.
  const method = (fetchOptions.method ?? "GET").toUpperCase();
  if (UNSAFE_METHODS.has(method)) {
    const csrf = getCsrfToken();
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }

  // Don't force Content-Type for FormData (browser sets it with boundary)
  const isFormData = fetchOptions.body instanceof FormData;
  if (!isFormData && !headers.has("Content-Type") && fetchOptions.body) {
    headers.set("Content-Type", "application/json");
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...fetchOptions,
      headers,
      // Always send credentials so the HttpOnly cookie is included on auth
      // endpoints (refresh, logout). Has no effect on non-auth endpoints.
      credentials: "include",
    });
  } catch (cause) {
    // `fetch` rejects (a TypeError) only when nothing came back: no
    // connection, or the server is down. An aborted request stays as it is.
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(
      "You're not connected. Check your connection and try again.",
      0,
      "offline",
    );
  }

  // Token refresh on 401
  if (res.status === 401 && !_isRetry && !skipAuth) {
    const result = await refreshSession();

    if (result.outcome === "ok") {
      // Retry original request with the new token
      return apiFetch<T>(path, { ...options, _isRetry: true });
    }
    if (result.outcome === "transient") {
      // Couldn't refresh right now (rate limit, server or network blip). The
      // session is probably fine — fail this one request, keep the user signed
      // in with their work on screen.
      throw new ApiError(
        "Couldn't reach the server. Please try again in a moment.",
        503,
        "refresh_unavailable",
      );
    }
    signalSessionEnded(result.outcome);
    throw new ApiError("Session expired. Please sign in again.", 401);
  }

  if (!res.ok) {
    const data = await res.json().catch(() => null);
    // Backend custom exception handler returns { code, message }.
    // CSRF / IP-restriction middleware returns { detail }.
    // Handle both formats.
    const message =
      data?.message ??
      (typeof data?.detail === "string" ? data.detail : null) ??
      `Request failed with status ${res.status}`;
    const code: string | null =
      typeof data?.code === "string" ? data.code : null;
    noteOfficeOnly(code);
    throw new ApiError(
      typeof message === "string" ? message : JSON.stringify(message),
      res.status,
      code,
      data?.details ?? null,
    );
  }

  // Return null for 204 No Content
  if (res.status === 204) return null as T;

  return res.json() as Promise<T>;
}

/**
 * Fetch a binary response (e.g. a PDF) as a Blob, with the same Bearer-token
 * auth and 401-refresh handling as apiFetch. Needed because authenticated file
 * endpoints can't be reached by a plain <a href> (the in-memory token isn't a
 * cookie, so the browser wouldn't attach it).
 */
async function apiFetchBlob(
  path: string,
  _isRetry = false,
  init?: { method?: "GET" | "POST"; body?: unknown },
): Promise<Blob> {
  const headers = new Headers();
  const token = authStore.getState().accessToken;
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const ticket = supportTicketFor(path);
  if (ticket) headers.set(SUPPORT_HEADER, ticket);

  const method = init?.method ?? "GET";
  if (UNSAFE_METHODS.has(method)) {
    const csrf = getCsrfToken();
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  if (init?.body !== undefined) headers.set("Content-Type", "application/json");

  const url = `${API_BASE}${path}`;
  const started = performance.now();
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers,
      credentials: "include",
      body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  } catch (cause) {
    /* `fetch` rejects with a bare `TypeError: Failed to fetch` for every
       network-layer failure, and the reason the browser actually logged is
       deliberately not readable from JavaScript. Surfacing that message on
       its own sent us hunting a server bug that did not exist — the request
       had never left the machine. So report what we do know: that nothing
       came back, which URL, and how long it survived before dying. */
    const ms = Math.round(performance.now() - started);
    console.error("[apiFetchBlob] request never completed", {
      url,
      elapsedMs: ms,
      hadToken: Boolean(token),
      pageOrigin: window.location.origin,
      apiBase: API_BASE,
      cause,
    });
    throw new ApiError(
      `The browser dropped this request after ${ms}ms — it never reached the ` +
        `server, so there is no status to report. Open DevTools \u2192 Network, ` +
        `click the red ${path.split("?")[0]} row and read its Status: an ` +
        `extension or ad-blocker shows ERR_BLOCKED_BY_CLIENT, a dropped ` +
        `tunnel shows ERR_CONNECTION_RESET or ERR_EMPTY_RESPONSE, and a ` +
        `mismatched origin shows a CORS error.`,
      0,
      "network_unreachable",
      { url, elapsedMs: ms, pageOrigin: window.location.origin, apiBase: API_BASE },
    );
  }

  if (res.status === 401 && !_isRetry) {
    const result = await refreshSession();
    if (result.outcome === "ok") return apiFetchBlob(path, true, init);
    if (result.outcome === "transient") {
      throw new ApiError(
        "Couldn't reach the server. Please try again in a moment.",
        503,
        "refresh_unavailable",
      );
    }
    signalSessionEnded(result.outcome);
    throw new ApiError("Session expired. Please sign in again.", 401);
  }

  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const message =
      data?.message ??
      (typeof data?.detail === "string" ? data.detail : null) ??
      `Request failed with status ${res.status}`;
    const code = typeof data?.code === "string" ? data.code : null;
    noteOfficeOnly(code);
    throw new ApiError(
      typeof message === "string" ? message : JSON.stringify(message),
      res.status,
      code,
    );
  }

  return res.blob();
}

export const apiClient = {
  get<T>(path: string, options?: FetchOptions) {
    return apiFetch<T>(path, { ...options, method: "GET" });
  },
  post<T>(path: string, body: unknown, options?: FetchOptions) {
    return apiFetch<T>(path, {
      ...options,
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  put<T>(path: string, body: unknown, options?: FetchOptions) {
    return apiFetch<T>(path, {
      ...options,
      method: "PUT",
      body: JSON.stringify(body),
    });
  },
  patch<T>(path: string, body: unknown, options?: FetchOptions) {
    return apiFetch<T>(path, {
      ...options,
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },
  delete<T>(path: string, options?: FetchOptions) {
    return apiFetch<T>(path, { ...options, method: "DELETE" });
  },
  /** Authenticated binary GET — returns a Blob (e.g. for PDF view/download). */
  getBlob(path: string) {
    return apiFetchBlob(path);
  },
  /** Authenticated binary POST (e.g. a PDF generated from a JSON body, such as
   *  a label sheet for several selected ids — too many for a query string). */
  postBlob(path: string, body: unknown) {
    return apiFetchBlob(path, false, { method: "POST", body });
  },
  /** For multipart/form-data uploads — browser sets Content-Type with boundary.
   *  An upload in progress counts as activity for the idle timeout. */
  postForm<T>(path: string, formData: FormData, options?: FetchOptions) {
    const release = holdActivity();
    return apiFetch<T>(path, { ...options, method: "POST", body: formData }).finally(
      release,
    );
  },
  putForm<T>(path: string, formData: FormData, options?: FetchOptions) {
    const release = holdActivity();
    return apiFetch<T>(path, { ...options, method: "PUT", body: formData }).finally(
      release,
    );
  },
  patchForm<T>(path: string, formData: FormData, options?: FetchOptions) {
    const release = holdActivity();
    return apiFetch<T>(path, { ...options, method: "PATCH", body: formData }).finally(
      release,
    );
  },
};

export { API_BASE };
