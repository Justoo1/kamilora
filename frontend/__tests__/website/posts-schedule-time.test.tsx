/**
 * The schedule helper: a date and time typed in the company's time zone
 * become the instant they name, whatever zone the browser is in.
 */

import { isInFuture, isoToZoned, zonedToIso } from "@/components/website/posts/schedule-time";

describe("zonedToIso", () => {
  it("writes the zone's offset, not the browser's", () => {
    expect(zonedToIso("2026-03-09", "08:30", "Africa/Nairobi")).toBe("2026-03-09T08:30:00+03:00");
    expect(zonedToIso("2026-03-09", "08:30", "UTC")).toBe("2026-03-09T08:30:00+00:00");
    expect(zonedToIso("2026-03-09", "08:30", "Asia/Kolkata")).toBe("2026-03-09T08:30:00+05:30");
  });

  it("follows daylight saving time", () => {
    expect(zonedToIso("2026-01-15", "09:00", "America/New_York")).toBe("2026-01-15T09:00:00-05:00");
    expect(zonedToIso("2026-07-01", "09:00", "America/New_York")).toBe("2026-07-01T09:00:00-04:00");
  });

  it("names the same instant the server will read", () => {
    const iso = zonedToIso("2026-07-01", "09:00", "America/New_York")!;
    expect(new Date(iso).toISOString()).toBe("2026-07-01T13:00:00.000Z");
  });

  it("refuses an hour the clocks skip", () => {
    expect(zonedToIso("2026-03-08", "02:30", "America/New_York")).toBeNull();
  });

  it("takes the first of an hour that happens twice", () => {
    expect(zonedToIso("2026-11-01", "01:30", "America/New_York")).toBe("2026-11-01T01:30:00-04:00");
  });

  it("refuses malformed values and unknown zones", () => {
    expect(zonedToIso("", "08:30", "UTC")).toBeNull();
    expect(zonedToIso("2026-03-09", "", "UTC")).toBeNull();
    expect(zonedToIso("09/03/2026", "08:30", "UTC")).toBeNull();
    expect(zonedToIso("2026-03-09", "08:30", "Nowhere/Land")).toBeNull();
  });
});

describe("isoToZoned", () => {
  it("shows an instant as the zone's date and time", () => {
    expect(isoToZoned("2026-03-09T05:30:00Z", "Africa/Nairobi")).toEqual({ date: "2026-03-09", time: "08:30" });
    // Late evening in UTC is already the next day in Nairobi.
    expect(isoToZoned("2026-03-09T22:15:00Z", "Africa/Nairobi")).toEqual({ date: "2026-03-10", time: "01:15" });
    expect(isoToZoned("2026-03-10T00:00:00Z", "UTC")).toEqual({ date: "2026-03-10", time: "00:00" });
  });

  it("round-trips with zonedToIso", () => {
    const iso = zonedToIso("2026-07-01", "23:45", "America/New_York")!;
    expect(isoToZoned(iso, "America/New_York")).toEqual({ date: "2026-07-01", time: "23:45" });
  });

  it("gives blanks for a value that is not a time", () => {
    expect(isoToZoned("not a date", "UTC")).toEqual({ date: "", time: "" });
  });
});

describe("isInFuture", () => {
  const now = new Date("2026-03-09T05:30:00Z").getTime();
  it("compares instants, not clock faces", () => {
    // 08:31 in Nairobi is one minute after 05:30 UTC.
    expect(isInFuture("2026-03-09T08:31:00+03:00", now)).toBe(true);
    expect(isInFuture("2026-03-09T08:30:00+03:00", now)).toBe(false);
    expect(isInFuture("2026-03-09T08:00:00+03:00", now)).toBe(false);
  });
});
