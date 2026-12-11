/**
 * The zone picker that replaces Odoo's CST/CDT/UTC dropdown.
 *
 * The legacy dropdown's options were *labels*: one of them was the literal
 * string "CST/CDT", so the reader picked a name and the server decided what it
 * meant — and `main.py` then compared the selection with `tz is not 'UTC'`,
 * string identity, so whether any conversion ran at all depended on CPython
 * interning the literal.
 *
 * The replacement carries IANA zones, which name a *rule* rather than an
 * offset. These assert the direction that matters: one zone, two dates, two
 * different answers, derived rather than typed in.
 */

import {
  REPORT_TIME_ZONES,
  formatInZone,
  utcToZonedWallClock,
  zoneAbbreviation,
  zoneLabel,
  zonedWallClockToUtc,
} from "@/lib/environmental";

/** 2026-01-15 18:00 UTC — noon in Chicago, standard time. */
const WINTER = new Date("2026-01-15T18:00:00Z");
/** 2026-07-15 17:00 UTC — noon in Chicago, daylight time. */
const SUMMER = new Date("2026-07-15T17:00:00Z");

describe("zoneAbbreviation", () => {
  it("resolves the same zone differently either side of the DST boundary", () => {
    expect(zoneAbbreviation("America/Chicago", WINTER)).toBe("CST");
    expect(zoneAbbreviation("America/Chicago", SUMMER)).toBe("CDT");
  });

  it("is stable for a zone that does not shift", () => {
    expect(zoneAbbreviation("UTC", WINTER)).toBe("UTC");
    expect(zoneAbbreviation("UTC", SUMMER)).toBe("UTC");
  });

  it("returns null rather than throwing on a zone the browser does not know", () => {
    expect(zoneAbbreviation("Mars/Olympus_Mons")).toBeNull();
  });
});

describe("zoneLabel", () => {
  it("names the city and the rule in force on the day", () => {
    expect(zoneLabel("America/Chicago", WINTER)).toBe("Chicago (CST)");
    expect(zoneLabel("America/New_York", SUMMER)).toBe("New York (EDT)");
  });

  it("does not repeat itself when the city is the abbreviation", () => {
    expect(zoneLabel("UTC", WINTER)).toBe("UTC");
  });

  it("labels every zone the picker offers", () => {
    for (const zone of REPORT_TIME_ZONES) {
      expect(zoneLabel(zone, WINTER)).not.toBe("");
    }
  });
});

describe("formatInZone", () => {
  it("renders one instant differently in two zones", () => {
    const chicago = formatInZone(SUMMER, "America/Chicago");
    const utc = formatInZone(SUMMER, "UTC");
    expect(chicago).not.toBe(utc);
    expect(chicago).toContain("12:00");
    expect(utc).toContain("5:00");
  });

  it("falls back to the browser's zone instead of throwing on an unknown one", () => {
    expect(() => formatInZone(SUMMER, "Mars/Olympus_Mons")).not.toThrow();
    expect(formatInZone(SUMMER, "Mars/Olympus_Mons")).toBe(SUMMER.toLocaleString());
  });

  it("accepts the ISO strings the readings API actually returns", () => {
    expect(formatInZone("2026-07-15T17:00:00+00:00", "UTC")).toBe(
      formatInZone(SUMMER, "UTC"),
    );
  });
});

/**
 * The custom range picker's two boxes are `datetime-local`, which carries no
 * offset — "2026-07-15T08:00" is a wall clock and nothing else. The zone
 * selector is what turns it into an instant, so these two functions are the
 * seam where a GLP export's range is decided. A one-hour error here is a
 * silently wrong document, not a visible failure.
 */
describe("zonedWallClockToUtc", () => {
  it("reads the same wall clock as different instants in different zones", () => {
    const chicago = zonedWallClockToUtc("2026-07-15T12:00", "America/Chicago");
    const utc = zonedWallClockToUtc("2026-07-15T12:00", "UTC");
    expect(chicago!.toISOString()).toBe("2026-07-15T17:00:00.000Z");
    expect(utc!.toISOString()).toBe("2026-07-15T12:00:00.000Z");
  });

  it("applies the offset in force on the day, not a fixed one", () => {
    // Same wall clock, same zone, six months apart: CST then CDT.
    const winter = zonedWallClockToUtc("2026-01-15T12:00", "America/Chicago");
    const summer = zonedWallClockToUtc("2026-07-15T12:00", "America/Chicago");
    expect(winter!.toISOString()).toBe("2026-01-15T18:00:00.000Z");
    expect(summer!.toISOString()).toBe("2026-07-15T17:00:00.000Z");
  });

  it("gets the hour right on the morning the clocks change", () => {
    // 2026-03-08 is US spring forward. 01:00 is still CST (UTC-6); 03:00 the
    // same morning is already CDT (UTC-5). A single-pass conversion gets one
    // of these wrong, which is the whole reason the second pass exists.
    expect(
      zonedWallClockToUtc("2026-03-08T01:00", "America/Chicago")!.toISOString(),
    ).toBe("2026-03-08T07:00:00.000Z");
    expect(
      zonedWallClockToUtc("2026-03-08T03:00", "America/Chicago")!.toISOString(),
    ).toBe("2026-03-08T08:00:00.000Z");
  });

  it("round-trips through utcToZonedWallClock", () => {
    for (const zone of REPORT_TIME_ZONES) {
      for (const wall of ["2026-01-15T08:30", "2026-07-15T22:45"]) {
        const instant = zonedWallClockToUtc(wall, zone);
        expect(utcToZonedWallClock(instant!, zone)).toBe(wall);
      }
    }
  });

  it("returns null on anything that is not a wall clock", () => {
    expect(zonedWallClockToUtc("", "UTC")).toBeNull();
    expect(zonedWallClockToUtc("2026-07-15", "UTC")).toBeNull();
    expect(zonedWallClockToUtc("yesterday", "UTC")).toBeNull();
  });

  it("falls back to the reader's own zone rather than refusing an unknown one", () => {
    expect(zonedWallClockToUtc("2026-07-15T12:00", "Mars/Olympus_Mons")).toBeInstanceOf(
      Date,
    );
  });
});

describe("utcToZonedWallClock", () => {
  it("produces the format a datetime-local input accepts", () => {
    expect(utcToZonedWallClock("2026-07-15T17:00:00Z", "America/Chicago")).toBe(
      "2026-07-15T12:00",
    );
  });

  it("renders midnight as 00, not 24", () => {
    expect(utcToZonedWallClock("2026-07-15T00:00:00Z", "UTC")).toBe(
      "2026-07-15T00:00",
    );
  });

  it("returns an empty string for an unusable instant", () => {
    expect(utcToZonedWallClock("not a date", "UTC")).toBe("");
  });
});
