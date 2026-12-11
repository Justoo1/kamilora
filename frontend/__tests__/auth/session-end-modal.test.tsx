import { render, screen, waitFor, fireEvent, act } from "@testing-library/react";

// ── Mocks ─────────────────────────────────────────────────────────────────────

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace })),
}));

jest.mock("@/store/auth-store", () => ({
  authStore: { getState: () => ({ setAccessToken: jest.fn() }) },
}));

// Keep the real ApiError + API_BASE, mock only the apiClient methods.
jest.mock("@/lib/api-client", () => {
  const actual = jest.requireActual("@/lib/api-client");
  return {
    ...actual,
    apiClient: { post: jest.fn(), get: jest.fn() },
  };
});

// Refreshes go through the cross-tab coordinator; drive its outcomes directly.
const mockRefreshSession = jest.fn();
jest.mock("@/lib/refresh-coordinator", () => ({
  refreshSession: () => mockRefreshSession(),
  onAuthBroadcast: () => () => {},
  broadcastLogout: jest.fn(),
}));

// Deterministic device id — real localStorage/document.cookie access isn't
// what these tests care about (that's covered by device-id.test.ts).
const mockGetDeviceId = jest.fn(() => "this-device");
jest.mock("@/lib/device-id", () => ({
  getDeviceId: () => mockGetDeviceId(),
}));

import { apiClient } from "@/lib/api-client";
import type { RefreshOutcome } from "@/lib/refresh-coordinator";
import { AuthProvider } from "@/context/auth-context";

// jsdom has no EventSource — stub the bits the provider touches, capturing
// the "session_revoked" listener so tests can fire synthetic events at it.
let capturedRevokedListener: ((ev: MessageEvent) => void) | null = null;
class MockEventSource {
  onerror: (() => void) | null = null;
  addEventListener(type: string, listener: EventListener) {
    if (type === "session_revoked") {
      capturedRevokedListener = listener as (ev: MessageEvent) => void;
    }
  }
  removeEventListener(type: string) {
    if (type === "session_revoked") capturedRevokedListener = null;
  }
  close() {}
}
beforeAll(() => {
  // @ts-expect-error - assigning a stub onto the global
  global.EventSource = MockEventSource;
});

const mockGet = apiClient.get as jest.Mock;

/** A syntactically-valid JWT whose payload exp is far in the future, so the
 *  proactive refresh timer is scheduled far out and never fires mid-test. */
function futureJwt(): string {
  const exp = Math.floor(Date.now() / 1000) + 3600;
  const payload = btoa(JSON.stringify({ exp }));
  return `header.${payload}.sig`;
}

const USER = {
  id: "u1",
  email: "user@example.com",
  full_name: "Test User",
  is_admin: false,
  active: true,
  email_verified: true,
  is_locked: false,
  last_login: null,
  profile: null,
  groups: [],
  partner: null,
};

/** Render the provider, let bootstrap authenticate, then drive a tab-focus
 *  refresh whose outcome is controlled by `refreshErr`. */
async function renderAndRefreshWith(outcome: RefreshOutcome) {
  // First call = bootstrap → succeed; the visibility refresh after it fails.
  mockRefreshSession
    .mockResolvedValueOnce({ outcome: "ok", token: futureJwt() })
    .mockResolvedValue(outcome);
  mockGet.mockResolvedValue(USER);

  render(
    <AuthProvider>
      <div>app</div>
    </AuthProvider>,
  );

  // Wait until bootstrap has authenticated (the cookie is set synchronously
  // in the same tick as the `setState({status: "authenticated", ...})` call,
  // but — critically — that's BEFORE React actually processes/commits the
  // queued update, since this all runs outside any `act()` scope). So the
  // cookie alone is not proof the "authenticated" render has committed; the
  // explicit `act(async () => {})` below forces React to flush that pending
  // update (and run its effects, including the ref sync auth-context.tsx
  // relies on) before we fire the event that depends on it.
  await waitFor(() => expect(document.cookie).toMatch(/kamilora_session=1/));
  await act(async () => {});

  // Tab regains focus → triggers a silent refresh (which now fails).
  fireEvent(document, new Event("visibilitychange"));
}

/** Render the provider and let bootstrap authenticate, without driving any
 *  refresh afterward — used by the SSE-event tests below. */
async function renderAuthenticated() {
  mockRefreshSession.mockResolvedValue({ outcome: "ok", token: futureJwt() });
  mockGet.mockResolvedValue(USER);

  render(
    <AuthProvider>
      <div>app</div>
    </AuthProvider>,
  );

  await waitFor(() => expect(document.cookie).toMatch(/kamilora_session=1/));
  await act(async () => {});
}

afterEach(() => {
  jest.clearAllMocks();
  mockRefreshSession.mockReset();
  capturedRevokedListener = null;
  mockGetDeviceId.mockReturnValue("this-device");
  // The provider sets this cookie on successful bootstrap; clear it so the
  // next test's wait on it can't be satisfied by a previous test's leftover.
  document.cookie = "kamilora_session=; path=/; max-age=0";
});

describe("end-of-session modal", () => {
  it(
    "shows the timeout modal (Log in, no reclaim) when refresh returns session_expired",
    async () => {
      await renderAndRefreshWith({ outcome: "expired" });

      // Generous timeout: under a full parallel test-suite run (20+ jsdom
      // environments contending for CPU) this chain (visibilitychange →
      // rejected refresh → setSessionEnd → re-render) has been observed
      // taking several times longer than in isolation, and the default
      // 1000ms is not always enough headroom. The `it()` timeout below is
      // raised past this so Jest's own per-test timeout doesn't fire first.
      expect(
        await screen.findByText(/session expired/i, {}, { timeout: 10_000 }),
      ).toBeInTheDocument();
      expect(
        screen.getByText(/your session has expired\. please log in again/i),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /^log in$/i })).toBeInTheDocument();
      // The reclaim affordance must NOT appear for a plain timeout.
      expect(screen.queryByText(/another browser or device/i)).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /stay here/i })).not.toBeInTheDocument();
    },
    15_000,
  );

  it(
    "shows the reclaim modal (Stay here) when refresh returns session_revoked",
    async () => {
      await renderAndRefreshWith({ outcome: "revoked" });

      expect(
        await screen.findByText(/session disconnected/i, {}, { timeout: 10_000 }),
      ).toBeInTheDocument();
      expect(screen.getByText(/another browser or device/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /stay here/i })).toBeInTheDocument();
      expect(screen.queryByText(/your session has expired/i)).not.toBeInTheDocument();
    },
    15_000,
  );
});

describe("session_revoked SSE event — device filtering", () => {
  it("is ignored when revoked_device_ids does not include this device", async () => {
    await renderAuthenticated();
    expect(capturedRevokedListener).not.toBeNull();

    act(() => {
      capturedRevokedListener!({
        data: JSON.stringify({
          reason: "new_login",
          new_session_event_id: "other-event-id",
          revoked_device_ids: ["some-other-device"],
        }),
      } as MessageEvent);
    });

    // Give any (incorrect) state update a chance to flush before asserting
    // the modal never showed.
    await act(async () => {});
    expect(screen.queryByText(/session disconnected/i)).not.toBeInTheDocument();
  });

  it("shows the reclaim modal when revoked_device_ids includes this device", async () => {
    await renderAuthenticated();
    expect(capturedRevokedListener).not.toBeNull();

    act(() => {
      capturedRevokedListener!({
        data: JSON.stringify({
          reason: "new_login",
          new_session_event_id: "other-event-id",
          revoked_device_ids: ["this-device"],
        }),
      } as MessageEvent);
    });

    expect(
      await screen.findByText(/session disconnected/i, {}, { timeout: 10_000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /stay here/i })).toBeInTheDocument();
  });
});
