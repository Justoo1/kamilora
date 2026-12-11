/** Refresh outcomes are classified so only a real refusal ends a session, and
 *  concurrent callers share one request. */

const mockSetAccessToken = jest.fn();
jest.mock("@/store/auth-store", () => ({
  authStore: { getState: () => ({ setAccessToken: mockSetAccessToken }) },
}));
jest.mock("@/lib/device-id", () => ({ getDeviceId: () => "dev-1" }));

import {
  refreshSession,
  __resetRefreshCoordinatorForTests,
} from "@/lib/refresh-coordinator";

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  } as Response;
}

const fetchMock = jest.fn();

beforeEach(() => {
  __resetRefreshCoordinatorForTests();
  fetchMock.mockReset();
  mockSetAccessToken.mockReset();
  global.fetch = fetchMock as unknown as typeof fetch;
});

describe("refreshSession", () => {
  it("returns the new token and stores it", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { access_token: "tok-1" }));
    await expect(refreshSession()).resolves.toEqual({ outcome: "ok", token: "tok-1" });
    expect(mockSetAccessToken).toHaveBeenCalledWith("tok-1");
  });

  it.each([
    [429, { code: "too_many_requests" }],
    [500, { code: "internal_server_error" }],
    [503, {}],
  ])("treats HTTP %i as transient, not a sign-out", async (status, body) => {
    fetchMock.mockResolvedValueOnce(jsonResponse(status, body));
    await expect(refreshSession()).resolves.toEqual({ outcome: "transient" });
  });

  it("treats a network error as transient", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(refreshSession()).resolves.toEqual({ outcome: "transient" });
  });

  it("maps session_revoked and session_expired", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { code: "session_revoked" }));
    await expect(refreshSession()).resolves.toEqual({ outcome: "revoked" });
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { code: "session_expired" }));
    await expect(refreshSession()).resolves.toEqual({ outcome: "expired" });
  });

  it("re-issues the CSRF cookie and retries once on a CSRF refusal", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(403, { detail: "CSRF token invalid" }))
      .mockResolvedValueOnce(jsonResponse(200, { csrf_token: "x" })) // GET /auth/csrf-token
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "tok-2" }));
    await expect(refreshSession()).resolves.toEqual({ outcome: "ok", token: "tok-2" });
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/auth\/csrf-token$/);
  });

  it("shares one request between concurrent callers", async () => {
    let resolve!: (r: Response) => void;
    fetchMock.mockReturnValueOnce(new Promise<Response>((r) => (resolve = r)));
    const a = refreshSession();
    const b = refreshSession();
    resolve(jsonResponse(200, { access_token: "tok-3" }));
    await expect(Promise.all([a, b])).resolves.toEqual([
      { outcome: "ok", token: "tok-3" },
      { outcome: "ok", token: "tok-3" },
    ]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("reuses a token refreshed moments ago instead of rotating again", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { access_token: "tok-4" }));
    await refreshSession();
    await expect(refreshSession()).resolves.toEqual({ outcome: "ok", token: "tok-4" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
