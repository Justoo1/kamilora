/** AuthProvider and a device set up for working offline: the PIN instead of
 *  "Can't reach the server", the offline state, going back online, and the
 *  device's data on sign-out and on a deactivated account. */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace, push: jest.fn() })),
}));

jest.mock("@/store/auth-store", () => ({
  authStore: { getState: () => ({ setAccessToken: jest.fn(), accessToken: null }) },
}));

jest.mock("@/lib/api-client", () => {
  const actual = jest.requireActual("@/lib/api-client");
  return { ...actual, apiClient: { post: jest.fn(), get: jest.fn() } };
});

jest.mock("@/lib/device-id", () => ({ getDeviceId: () => "this-device" }));

const mockRefreshSession = jest.fn();
jest.mock("@/lib/refresh-coordinator", () => ({
  refreshSession: () => mockRefreshSession(),
  broadcastLogout: jest.fn(),
  onAuthBroadcast: () => () => {},
}));

const mockReadProfile = jest.fn();
const mockUnlock = jest.fn();
const mockWipe = jest.fn();
const mockSignOutDevice = jest.fn();
jest.mock("@/lib/offline/device", () => ({
  readProfile: () => mockReadProfile(),
  unlockWithPin: (pin: string) => mockUnlock(pin),
  wipeDevice: () => mockWipe(),
  signOutDevice: () => mockSignOutDevice(),
  WARN_PIN_TRIES_LEFT: 3,
}));
const mockLock = jest.fn();
jest.mock("@/lib/offline/session", () => ({ lockDevice: () => mockLock() }));

import { apiClient } from "@/lib/api-client";
import { AuthProvider, useAuth } from "@/context/auth-context";

class MockEventSource {
  onerror: (() => void) | null = null;
  addEventListener() {}
  removeEventListener() {}
  close() {}
}

const mockGet = apiClient.get as jest.Mock;
const mockPost = apiClient.post as jest.Mock;

const PROFILE = { userId: "u1", userName: "Efua Owusu" };
const USER = {
  id: "u1",
  email: "efua@example.com",
  full_name: "Efua Owusu",
  is_admin: false,
  active: true,
  email_verified: true,
  is_locked: false,
  last_login: null,
  profile: null,
  groups: [],
  partner: null,
};

function futureJwt(): string {
  return `h.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))}.s`;
}

function Status() {
  const { state, logout, offlineSignInNeeded } = useAuth();
  return (
    <div>
      <span data-testid="status">{state.status}</span>
      <span data-testid="who">{state.status === "offline" ? state.user.name : ""}</span>
      <span data-testid="sign-in-needed">{String(offlineSignInNeeded)}</span>
      <button onClick={() => logout()}>Log out</button>
    </div>
  );
}

function setOnline(value: boolean) {
  Object.defineProperty(window.navigator, "onLine", { configurable: true, get: () => value });
}

beforeAll(() => {
  // @ts-expect-error - stub onto the global
  global.EventSource = MockEventSource;
});

beforeEach(() => {
  jest.clearAllMocks();
  mockPost.mockResolvedValue({});
  setOnline(false);
  window.history.pushState({}, "", "/attendance/take");
});

afterEach(() => setOnline(true));

function renderProvider() {
  return render(
    <AuthProvider>
      <Status />
    </AuthProvider>,
  );
}

it("offers the PIN instead of 'Can't reach the server' and goes offline with it", async () => {
  mockReadProfile.mockResolvedValue(PROFILE);
  mockRefreshSession.mockResolvedValue({ outcome: "transient" });
  renderProvider();

  expect(await screen.findByText("No connection")).toBeInTheDocument();
  expect(screen.getByText("Efua Owusu")).toBeInTheDocument();
  // No connection is known: one try, not ~15 s of retries.
  expect(mockRefreshSession).toHaveBeenCalledTimes(1);

  mockUnlock.mockResolvedValueOnce({ ok: false, reason: "wrong", triesLeft: 7 });
  fireEvent.change(screen.getByLabelText("PIN"), { target: { value: "nope-nope" } });
  fireEvent.click(screen.getByRole("button", { name: "Work offline" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Wrong PIN.");

  mockUnlock.mockResolvedValueOnce({ ok: false, reason: "wrong", triesLeft: 2 });
  fireEvent.change(screen.getByLabelText("PIN"), { target: { value: "nope-again" } });
  fireEvent.click(screen.getByRole("button", { name: "Work offline" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Wrong PIN. 2 tries left before everything on this device is deleted.",
  );

  mockUnlock.mockResolvedValueOnce({ ok: true, profile: PROFILE, expired: false });
  fireEvent.change(screen.getByLabelText("PIN"), { target: { value: "kente-2026" } });
  fireEvent.click(screen.getByRole("button", { name: "Work offline" }));
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("offline"));
  expect(screen.getByTestId("who")).toHaveTextContent("Efua Owusu");
  expect(mockUnlock).toHaveBeenLastCalledWith("kente-2026");
  expect(mockReplace).toHaveBeenCalledWith("/offline");
  expect(screen.queryByText("No connection")).not.toBeInTheDocument();
});

it("asks for the PIN before trying", async () => {
  mockReadProfile.mockResolvedValue(PROFILE);
  mockRefreshSession.mockResolvedValue({ outcome: "transient" });
  renderProvider();
  fireEvent.click(await screen.findByRole("button", { name: "Work offline" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("PIN is required.");
  expect(mockUnlock).not.toHaveBeenCalled();
});

it("without an offline profile it is the usual retry screen", async () => {
  mockReadProfile.mockResolvedValue(null);
  mockRefreshSession.mockResolvedValue({ outcome: "transient" });
  setOnline(true);
  jest.useFakeTimers();
  try {
    renderProvider();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(20_000);
    });
    expect(screen.getByText("Can't reach the server")).toBeInTheDocument();
  } finally {
    jest.useRealTimers();
  }
});

it("after ten wrong PINs it says everything was deleted", async () => {
  mockReadProfile.mockResolvedValue(PROFILE);
  mockRefreshSession.mockResolvedValue({ outcome: "transient" });
  mockUnlock.mockResolvedValue({ ok: false, reason: "wiped" });
  renderProvider();
  fireEvent.change(await screen.findByLabelText("PIN"), { target: { value: "wrong-pin" } });
  fireEvent.click(screen.getByRole("button", { name: "Work offline" }));
  expect(await screen.findByText("Can't reach the server")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("entered wrongly ten times");
});

async function goOffline() {
  mockReadProfile.mockResolvedValue(PROFILE);
  mockRefreshSession.mockResolvedValue({ outcome: "transient" });
  mockUnlock.mockResolvedValue({ ok: true, profile: PROFILE, expired: false });
  renderProvider();
  fireEvent.change(await screen.findByLabelText("PIN"), { target: { value: "kente-2026" } });
  fireEvent.click(screen.getByRole("button", { name: "Work offline" }));
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("offline"));
}

it("goes back online when the connection and the session are back", async () => {
  await goOffline();
  mockRefreshSession.mockResolvedValue({ outcome: "ok", token: futureJwt() });
  mockGet.mockResolvedValue(USER);
  setOnline(true);
  await act(async () => {
    window.dispatchEvent(new Event("online"));
  });
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
});

it("connected but signed out: asks to sign in and stays offline", async () => {
  await goOffline();
  mockRefreshSession.mockResolvedValue({ outcome: "expired" });
  setOnline(true);
  await act(async () => {
    window.dispatchEvent(new Event("online"));
  });
  await waitFor(() => expect(screen.getByTestId("sign-in-needed")).toHaveTextContent("true"));
  expect(screen.getByTestId("status")).toHaveTextContent("offline");
});

it("a deactivated account deletes the device's data", async () => {
  mockReadProfile.mockResolvedValue(PROFILE);
  mockRefreshSession.mockResolvedValue({ outcome: "inactive" });
  renderProvider();
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated"));
  expect(mockWipe).toHaveBeenCalled();
});

it("a deactivated account found while offline deletes the data and signs out", async () => {
  await goOffline();
  mockRefreshSession.mockResolvedValue({ outcome: "inactive" });
  setOnline(true);
  await act(async () => {
    window.dispatchEvent(new Event("online"));
  });
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated"));
  expect(mockWipe).toHaveBeenCalled();
});

it("signing out lets the device drop its downloads; a session ending locks it", async () => {
  mockReadProfile.mockResolvedValue(null);
  mockRefreshSession.mockResolvedValue({ outcome: "ok", token: futureJwt() });
  mockGet.mockResolvedValue(USER);
  setOnline(true);
  renderProvider();
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
  fireEvent.click(screen.getByRole("button", { name: "Log out" }));
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated"));
  expect(mockSignOutDevice).toHaveBeenCalled();
  expect(mockLock).toHaveBeenCalled();
});

it("a session ended as inactive under a request deletes the device's data", async () => {
  mockReadProfile.mockResolvedValue(null);
  mockRefreshSession.mockResolvedValue({ outcome: "ok", token: futureJwt() });
  mockGet.mockResolvedValue(USER);
  setOnline(true);
  renderProvider();
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
  act(() => {
    window.dispatchEvent(new CustomEvent("auth:session-ended", { detail: { reason: "inactive" } }));
  });
  await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("unauthenticated"));
  expect(mockWipe).toHaveBeenCalled();
});
