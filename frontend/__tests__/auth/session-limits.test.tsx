/** Session limits in AuthProvider: the idle countdown, staying signed in,
 *  the sign-out at the limit (told to the server once, siblings told, the
 *  login page told why), the activity report, a refresh the server refused
 *  at a limit, and the maximum session length from the token's `sxp`. */

import { render, screen, waitFor, act, fireEvent } from "@testing-library/react";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace })),
}));

let mockAccessToken: string | null = null;
jest.mock("@/store/auth-store", () => ({
  authStore: {
    getState: () => ({
      accessToken: mockAccessToken,
      setAccessToken: (t: string | null) => {
        mockAccessToken = t;
      },
    }),
  },
}));

jest.mock("@/lib/api-client", () => {
  const actual = jest.requireActual("@/lib/api-client");
  return { ...actual, apiClient: { post: jest.fn(), get: jest.fn() } };
});

jest.mock("@/lib/device-id", () => ({ getDeviceId: () => "this-device" }));

const mockRefreshSession = jest.fn();
const mockBroadcastLogout = jest.fn();
jest.mock("@/lib/refresh-coordinator", () => ({
  refreshSession: () => mockRefreshSession(),
  broadcastLogout: () => mockBroadcastLogout(),
  onAuthBroadcast: () => () => {},
}));

import { apiClient } from "@/lib/api-client";
import { AuthProvider, useAuth } from "@/context/auth-context";
import { resetActivity, takeSignedOutNote } from "@/lib/idle-tracker";

class MockEventSource {
  onerror: (() => void) | null = null;
  addEventListener() {}
  removeEventListener() {}
  close() {}
}
beforeAll(() => {
  // @ts-expect-error - stub onto the global
  global.EventSource = MockEventSource;
});

const mockPost = apiClient.post as jest.Mock;
const mockGet = apiClient.get as jest.Mock;

const T0 = new Date("2026-11-03T09:00:00Z").getTime();

function jwt(claims: Record<string, number>): string {
  return `h.${btoa(JSON.stringify(claims))}.s`;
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
  enabled_apps: null,
  feature_sop_reviewer_enabled: false,
  session_idle_timeout_minutes: 5,
  session_idle_warning_seconds: 60,
  session_max_hours: 24,
};

function Status() {
  const { state } = useAuth();
  return <span data-testid="status">{state.status}</span>;
}

async function renderSignedIn(token: string) {
  mockRefreshSession.mockResolvedValue({ outcome: "ok", token });
  mockGet.mockResolvedValue(USER);
  mockPost.mockResolvedValue({});
  render(
    <AuthProvider>
      <Status />
    </AuthProvider>,
  );
  await waitFor(() =>
    expect(screen.getByTestId("status")).toHaveTextContent("authenticated"),
  );
}

async function advance(ms: number) {
  await act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });
}

const logoutCalls = () => mockPost.mock.calls.filter(([path]) => path === "/auth/logout");
const activityCalls = () =>
  mockPost.mock.calls.filter(([path]) => path === "/auth/activity");

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
  window.localStorage.clear();
  resetActivity(T0);
  mockAccessToken = null;
});

afterEach(() => {
  jest.useRealTimers();
  jest.clearAllMocks();
  mockRefreshSession.mockReset();
  document.cookie = "kamilora_session=; path=/; max-age=0";
});

// An access token that outlives the test, so the timer refresh stays quiet.
const longToken = () => jwt({ exp: Math.floor(T0 / 1000) + 24 * 3600 });

describe("idle timeout", () => {
  it("counts down a minute before the limit, and staying keeps the session", async () => {
    await renderSignedIn(longToken());

    await advance(3 * 60_000 + 30_000);
    expect(screen.queryByText("Are you still there?")).not.toBeInTheDocument();

    await advance(40_000); // 4:10 idle of 5:00
    expect(screen.getByText("Are you still there?")).toBeInTheDocument();
    expect(screen.getByRole("alertdialog")).toHaveTextContent("0:50");

    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    await advance(1_000);
    expect(screen.queryByText("Are you still there?")).not.toBeInTheDocument();

    await advance(3 * 60_000);
    expect(screen.getByTestId("status")).toHaveTextContent("authenticated");
    expect(logoutCalls()).toHaveLength(0);
  });

  it("any input during the countdown is activity", async () => {
    await renderSignedIn(longToken());
    await advance(4 * 60_000 + 10_000);
    expect(screen.getByText("Are you still there?")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Shift" });
    await advance(1_000);
    expect(screen.queryByText("Are you still there?")).not.toBeInTheDocument();
  });

  it("signs out at the limit, tells the server why, and leaves the login page a note", async () => {
    await renderSignedIn(longToken());
    await advance(5 * 60_000 + 1_000);

    expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated");
    expect(logoutCalls()).toEqual([["/auth/logout", { reason: "idle" }]]);
    expect(mockBroadcastLogout).toHaveBeenCalledTimes(1);
    expect(mockReplace).toHaveBeenCalled();
    expect(takeSignedOutNote()).toMatchObject({ reason: "idle", minutes: 5 });
  });

  it("reports activity to the server at most once a minute", async () => {
    await renderSignedIn(longToken());
    for (let i = 0; i < 12; i++) {
      fireEvent.pointerDown(window);
      await advance(10_000);
    }
    // Two minutes of steady work: a ping per minute, not one per input.
    expect(activityCalls().length).toBeGreaterThanOrEqual(1);
    expect(activityCalls().length).toBeLessThanOrEqual(2);
  });

  it("does not report a minute with no activity", async () => {
    await renderSignedIn(longToken());
    await advance(3 * 60_000);
    expect(activityCalls()).toHaveLength(0);
  });
});

describe("a refresh the server refused at a limit", () => {
  it("signs out to the login page without a second revoke", async () => {
    // A token about to expire, so the timer refresh runs within the test.
    await renderSignedIn(jwt({ exp: Math.floor(T0 / 1000) + 90 }));
    mockRefreshSession.mockResolvedValue({ outcome: "idle" });

    await advance(60_000);

    expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated");
    expect(logoutCalls()).toHaveLength(0);
    expect(takeSignedOutNote()).toMatchObject({ reason: "idle" });
  });
});

describe("maximum session length", () => {
  it("warns before the session's end and signs out at it, however active", async () => {
    const sxp = Math.floor(T0 / 1000) + 3 * 60;
    await renderSignedIn(jwt({ exp: Math.floor(T0 / 1000) + 24 * 3600, sxp }));
    mockAccessToken = jwt({ exp: Math.floor(T0 / 1000) + 24 * 3600, sxp });

    for (let i = 0; i < 13; i++) {
      fireEvent.keyDown(window, { key: "a" });
      await advance(10_000);
    }
    // 2:10 in, a busy user: the 24-hour notice shows anyway.
    expect(screen.getByText("Session ending")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    await advance(1_000);
    expect(screen.queryByText("Session ending")).not.toBeInTheDocument();

    await advance(60_000);
    expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated");
    expect(logoutCalls()).toEqual([["/auth/logout", { reason: "max_age" }]]);
    expect(takeSignedOutNote()).toMatchObject({ reason: "max_age", hours: 24 });
  });
});

describe("limits changed on Settings → Technical → Session Management", () => {
  it("reach an open tab at its next renewal", async () => {
    // Renews a minute in (60 s before this token's expiry).
    await renderSignedIn(jwt({ exp: Math.floor(T0 / 1000) + 120 }));
    mockRefreshSession.mockResolvedValue({ outcome: "ok", token: longToken() });
    mockGet.mockResolvedValue({ ...USER, session_idle_timeout_minutes: 10 });

    await advance(4 * 60_000 + 30_000);
    // Under the old 5 minutes this tab would be counting down by now.
    expect(screen.queryByText("Are you still there?")).not.toBeInTheDocument();
    expect(mockGet).toHaveBeenCalledWith("/users/me");

    await advance(5 * 60_000); // 9:30 idle of the new 10:00
    expect(screen.getByText("Are you still there?")).toBeInTheDocument();
  });
});
