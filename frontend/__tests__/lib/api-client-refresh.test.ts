/** A 401 triggers a refresh; only a refusal ends the session. A refresh that
 *  merely couldn't happen (429 / 5xx / offline) fails the one request and
 *  leaves the user signed in. */

const mockRefreshSession = jest.fn();
jest.mock("@/lib/refresh-coordinator", () => ({
  refreshSession: () => mockRefreshSession(),
}));
jest.mock("@/store/auth-store", () => ({
  authStore: { getState: () => ({ accessToken: "old", setAccessToken: jest.fn() }) },
}));
jest.mock("@/lib/device-id", () => ({ getDeviceId: () => "dev-1" }));

import { apiClient, ApiError } from "@/lib/api-client";

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  } as Response;
}

const fetchMock = jest.fn();
const sessionEnded = jest.fn();

beforeEach(() => {
  fetchMock.mockReset();
  mockRefreshSession.mockReset();
  sessionEnded.mockReset();
  global.fetch = fetchMock as unknown as typeof fetch;
  window.addEventListener("auth:session-ended", sessionEnded);
});

afterEach(() => {
  window.removeEventListener("auth:session-ended", sessionEnded);
});

describe("apiClient 401 handling", () => {
  it("retries the request after a successful refresh", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { code: "token_expired" }))
      .mockResolvedValueOnce(jsonResponse(200, { ok: true }));
    mockRefreshSession.mockResolvedValueOnce({ outcome: "ok", token: "new" });

    await expect(apiClient.get("/things")).resolves.toEqual({ ok: true });
    expect(sessionEnded).not.toHaveBeenCalled();
  });

  it("keeps the session when the refresh is only transiently unavailable", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { code: "token_expired" }));
    mockRefreshSession.mockResolvedValueOnce({ outcome: "transient" });

    const err = await apiClient.get("/things").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("refresh_unavailable");
    expect(sessionEnded).not.toHaveBeenCalled();
  });

  it.each(["expired", "revoked", "failed"] as const)(
    "ends the session when the refresh is refused (%s)",
    async (outcome) => {
      fetchMock.mockResolvedValueOnce(jsonResponse(401, {}));
      mockRefreshSession.mockResolvedValueOnce({ outcome });

      await expect(apiClient.get("/things")).rejects.toBeInstanceOf(ApiError);
      expect(sessionEnded).toHaveBeenCalledTimes(1);
      expect((sessionEnded.mock.calls[0][0] as CustomEvent).detail).toEqual({
        reason: outcome,
      });
    },
  );
});
