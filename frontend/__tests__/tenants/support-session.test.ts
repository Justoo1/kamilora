/**
 * Phase 15e: an operator's support session lives in one tab's
 * sessionStorage, rides on every API request but sign-in's own, and ends
 * the tab's session (never the operator's) when the server says so.
 */

jest.mock("@/lib/refresh-coordinator", () => ({ refreshSession: jest.fn() }));
jest.mock("@/store/auth-store", () => ({
  authStore: { getState: () => ({ accessToken: "operator-token", setAccessToken: jest.fn() }) },
}));
jest.mock("@/lib/device-id", () => ({ getDeviceId: () => "dev-1" }));

import { apiClient } from "@/lib/api-client";
import {
  SUPPORT_HEADER,
  getSupportSession,
  parseSupportStart,
  setSupportSession,
  supportStartUrl,
  supportTicketFor,
  type SupportSession,
} from "@/lib/support-session";

const SESSION: SupportSession = {
  ticket: "tkt.abc",
  until: "2026-12-21T12:00:00Z",
  schoolName: "Hilltop & Sons",
  accountId: "acc-1",
};

function jsonResponse(status: number, body: unknown): Response {
  return { ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body) } as Response;
}

const fetchMock = jest.fn();
const replace = jest.fn();

beforeAll(() => {
  Object.defineProperty(window, "location", {
    value: { ...window.location, replace, pathname: "/apps" },
    writable: true,
  });
});

beforeEach(() => {
  fetchMock.mockReset();
  replace.mockReset();
  global.fetch = fetchMock as unknown as typeof fetch;
  window.sessionStorage.clear();
});

describe("the start address", () => {
  it("carries the ticket in the fragment and reads it back", () => {
    const url = supportStartUrl(SESSION);
    expect(url.startsWith("/operator/open-school#")).toBe(true);
    expect(url).not.toContain("?");
    expect(parseSupportStart(url.slice(url.indexOf("#")))).toEqual(SESSION);
  });

  it("refuses a fragment without a ticket", () => {
    expect(parseSupportStart("#u=x&a=y")).toBeNull();
    expect(parseSupportStart("")).toBeNull();
  });
});

describe("the ticket on requests", () => {
  it("is only sent while this tab has a session, and never to sign-in", () => {
    expect(supportTicketFor("/school/students")).toBeNull();
    setSupportSession(SESSION);
    expect(getSupportSession()).toEqual(SESSION);
    expect(supportTicketFor("/school/students")).toBe("tkt.abc");
    expect(supportTicketFor("/auth/refresh")).toBeNull();
  });

  it("rides beside the operator's own token", async () => {
    setSupportSession(SESSION);
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { ok: true }));
    await apiClient.get("/school/students");
    const headers = fetchMock.mock.calls[0][1].headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer operator-token");
    expect(headers.get(SUPPORT_HEADER)).toBe("tkt.abc");
  });

  it("ends the tab's session when the server says it has ended", async () => {
    setSupportSession(SESSION);
    fetchMock.mockResolvedValueOnce(
      jsonResponse(403, { code: "support_ended", message: "The school's support access has ended." }),
    );
    await expect(apiClient.get("/school/students")).rejects.toThrow();
    expect(getSupportSession()).toBeNull();
    expect(replace).toHaveBeenCalledWith("/operator/support-ended");
  });

  it("leaves an ordinary tab alone on the same refusal", async () => {
    const onState = jest.fn();
    window.addEventListener("auth:school-state", onState);
    fetchMock.mockResolvedValueOnce(jsonResponse(403, { code: "support_ended", message: "Ended" }));
    await expect(apiClient.get("/school/students")).rejects.toThrow();
    expect(replace).not.toHaveBeenCalled();
    expect(onState).toHaveBeenCalled();
    window.removeEventListener("auth:school-state", onState);
  });
});
