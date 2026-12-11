/** The idle tracker behind the session limits: what counts as activity, how
 *  tabs share it, long operations holding the session, the `sxp` claim, and
 *  the note the login page reads. */

import {
  claimLimitSignOut,
  holdActivity,
  lastActivity,
  markActivity,
  noteSignedOut,
  resetActivity,
  sessionEndFromToken,
  signedOutMessage,
  startIdleTracking,
  takeSignedOutNote,
} from "@/lib/idle-tracker";

const T0 = new Date("2026-11-03T09:00:00Z").getTime();

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
  window.localStorage.clear();
  resetActivity(T0);
});

afterEach(() => {
  jest.useRealTimers();
});

describe("activity", () => {
  it("moves forward on input and never backward", () => {
    markActivity(T0 + 1_000);
    expect(lastActivity()).toBe(T0 + 1_000);
    markActivity(T0 + 500);
    expect(lastActivity()).toBe(T0 + 1_000);
  });

  it("sees activity from another tab of the browser", () => {
    window.localStorage.setItem("kamilora:last-activity", String(T0 + 60_000));
    expect(lastActivity()).toBe(T0 + 60_000);
  });

  it("writes to shared storage at most every five seconds", () => {
    markActivity(T0 + 6_000);
    expect(window.localStorage.getItem("kamilora:last-activity")).toBe(String(T0 + 6_000));
    markActivity(T0 + 7_000);
    expect(window.localStorage.getItem("kamilora:last-activity")).toBe(String(T0 + 6_000));
    markActivity(T0 + 11_500);
    expect(window.localStorage.getItem("kamilora:last-activity")).toBe(String(T0 + 11_500));
  });

  it("counts keyboard, mouse and scrolling, but not coming back to the tab", () => {
    const stop = startIdleTracking();
    jest.setSystemTime(T0 + 120_000);
    document.dispatchEvent(new Event("visibilitychange"));
    expect(lastActivity()).toBe(T0);

    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    expect(lastActivity()).toBe(T0 + 120_000);

    jest.setSystemTime(T0 + 180_000);
    window.dispatchEvent(new Event("wheel"));
    expect(lastActivity()).toBe(T0 + 180_000);

    stop();
    jest.setSystemTime(T0 + 240_000);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    expect(lastActivity()).toBe(T0 + 180_000);
  });
});

describe("holding the session during a long operation", () => {
  it("keeps marking activity until released", () => {
    const release = holdActivity();
    jest.advanceTimersByTime(10 * 60_000);
    expect(lastActivity()).toBeGreaterThanOrEqual(T0 + 9 * 60_000);

    release();
    release(); // twice is harmless
    const afterRelease = lastActivity();
    jest.advanceTimersByTime(10 * 60_000);
    expect(lastActivity()).toBe(afterRelease);
  });
});

describe("the session end in the access token", () => {
  it("reads the sxp claim in milliseconds", () => {
    const token = `h.${btoa(JSON.stringify({ exp: 1, sxp: 1_800_000_000 }))}.s`;
    expect(sessionEndFromToken(token)).toBe(1_800_000_000_000);
  });

  it("has none without the claim or a token", () => {
    expect(sessionEndFromToken(`h.${btoa(JSON.stringify({ exp: 1 }))}.s`)).toBeNull();
    expect(sessionEndFromToken(null)).toBeNull();
    expect(sessionEndFromToken("not-a-jwt")).toBeNull();
  });
});

describe("signing out at a limit", () => {
  it("lets only the first tab tell the server", () => {
    expect(claimLimitSignOut(T0)).toBe(true);
    expect(claimLimitSignOut(T0 + 2_000)).toBe(false);
    expect(claimLimitSignOut(T0 + 15_000)).toBe(true);
  });

  it("leaves a note the login page reads once", () => {
    noteSignedOut({ reason: "idle", minutes: 30 });
    const note = takeSignedOutNote();
    expect(note && signedOutMessage(note)).toBe(
      "You were signed out after 30 minutes of inactivity.",
    );
    expect(takeSignedOutNote()).toBeNull();
  });

  it("ignores a stale note", () => {
    noteSignedOut({ reason: "max_age", hours: 24 });
    expect(takeSignedOutNote(T0 + 6 * 60_000)).toBeNull();
  });

  it("words each limit", () => {
    expect(signedOutMessage({ reason: "max_age", hours: 24, at: T0 })).toBe(
      "Your session reached its 24-hour limit. Sign in again.",
    );
    expect(signedOutMessage({ reason: "idle", at: T0 })).toBe(
      "You were signed out after a period of inactivity.",
    );
  });
});
