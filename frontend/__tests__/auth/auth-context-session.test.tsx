/** Sign-out behaviour of AuthProvider: a page load that can't reach the server
 *  waits and offers a retry instead of bouncing to /login; a refused refresh
 *  signs this tab out without revoking the shared session; a sibling tab's
 *  logout signs this tab out; a deliberate logout revokes and tells siblings. */

import { render, screen, waitFor, act, fireEvent } from "@testing-library/react";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace })),
}));

jest.mock("@/store/auth-store", () => ({
  authStore: { getState: () => ({ setAccessToken: jest.fn() }) },
}));

jest.mock("@/lib/api-client", () => {
  const actual = jest.requireActual("@/lib/api-client");
  return { ...actual, apiClient: { post: jest.fn(), get: jest.fn() } };
});

jest.mock("@/lib/device-id", () => ({ getDeviceId: () => "this-device" }));

const mockRefreshSession = jest.fn();
const mockBroadcastLogout = jest.fn();
let broadcastListener: ((msg: { type: string; token?: string }) => void) | null = null;
jest.mock("@/lib/refresh-coordinator", () => ({
  refreshSession: () => mockRefreshSession(),
  broadcastLogout: () => mockBroadcastLogout(),
  onAuthBroadcast: (fn: (msg: { type: string }) => void) => {
    broadcastListener = fn;
    return () => {
      broadcastListener = null;
    };
  },
}));

import { apiClient } from "@/lib/api-client";
import { AuthProvider, useAuth } from "@/context/auth-context";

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

function futureJwt(): string {
  const exp = Math.floor(Date.now() / 1000) + 3600;
  return `h.${btoa(JSON.stringify({ exp }))}.s`;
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

function Status() {
  const { state, logout } = useAuth();
  return (
    <div>
      <span data-testid="status">{state.status}</span>
      <button onClick={() => logout()}>Log out</button>
    </div>
  );
}

async function renderAuthenticated() {
  mockRefreshSession.mockResolvedValue({ outcome: "ok", token: futureJwt() });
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
  await act(async () => {});
}

afterEach(() => {
  jest.useRealTimers();
  jest.clearAllMocks();
  mockRefreshSession.mockReset();
  broadcastListener = null;
  document.cookie = "kamilora_session=; path=/; max-age=0";
});

describe("page load", () => {
  it("waits and offers a retry when the server can't be reached, instead of signing out", async () => {
    jest.useFakeTimers();
    mockRefreshSession.mockResolvedValue({ outcome: "transient" });
    render(
      <AuthProvider>
        <Status />
      </AuthProvider>,
    );

    // Run through every retry back-off.
    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await jest.advanceTimersByTimeAsync(10_000);
      });
    }

    expect(screen.getByText(/can.t reach the server/i)).toBeInTheDocument();
    expect(screen.getByTestId("status")).toHaveTextContent("loading");
    expect(mockReplace).not.toHaveBeenCalled();

    // Server is back → Try again signs the user straight in.
    mockRefreshSession.mockResolvedValue({ outcome: "ok", token: futureJwt() });
    mockGet.mockResolvedValue(USER);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    });
    await act(async () => {
      await jest.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByTestId("status")).toHaveTextContent("authenticated");
    expect(screen.queryByText(/can.t reach the server/i)).not.toBeInTheDocument();
  });

  it("goes to signed-out when there is no session", async () => {
    mockRefreshSession.mockResolvedValue({ outcome: "expired" });
    render(
      <AuthProvider>
        <Status />
      </AuthProvider>,
    );
    await waitFor(() =>
      expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated"),
    );
  });
});

describe("ending a session", () => {
  it("a refused refresh signs this tab out without revoking the shared session", async () => {
    await renderAuthenticated();
    mockPost.mockClear();

    act(() => {
      window.dispatchEvent(
        new CustomEvent("auth:session-ended", { detail: { reason: "failed" } }),
      );
    });

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/login"));
    expect(mockPost).not.toHaveBeenCalledWith("/auth/logout", expect.anything());
    expect(mockBroadcastLogout).not.toHaveBeenCalled();
  });

  it("a sibling tab's logout signs this tab out", async () => {
    await renderAuthenticated();
    act(() => {
      broadcastListener?.({ type: "logout" });
    });
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/login"));
    expect(mockPost).not.toHaveBeenCalledWith("/auth/logout", expect.anything());
  });

  it("clicking Log out revokes the session and tells the other tabs", async () => {
    await renderAuthenticated();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /log out/i }));
    });
    expect(mockPost).toHaveBeenCalledWith("/auth/logout", {});
    expect(mockBroadcastLogout).toHaveBeenCalled();
    expect(mockReplace).toHaveBeenCalledWith("/login");
  });
});
