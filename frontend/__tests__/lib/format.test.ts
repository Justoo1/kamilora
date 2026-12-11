import { DEFAULT_SETTINGS, dateIsoInZone, formatDate, type AppSettings } from "@/lib/format";

/**
 * A date-only value is the date it names, in every timezone.
 *
 * The formatter used to read "2024-03-06" as UTC midnight and convert it to
 * the company timezone, so in the US region every date-only field — invoice
 * dates, payment dates, an animal's date of birth — printed a day early.
 */

const chicago = (dateFormat: string): AppSettings => ({
  ...DEFAULT_SETTINGS,
  timezone: "America/Chicago",
  dateFormat,
});

describe("formatDate with a date-only value", () => {
  it("prints the date it names, west of Greenwich", () => {
    // The case that was wrong: Chicago is behind UTC, so UTC midnight there
    // is the evening before.
    expect(formatDate("2024-03-06", chicago("DD/MM/YYYY"))).toBe("06/03/2024");
    expect(formatDate("2024-03-06", chicago("MM/DD/YYYY"))).toBe("03/06/2024");
  });

  it("prints the date it names, east of Greenwich", () => {
    const sydney = { ...DEFAULT_SETTINGS, timezone: "Australia/Sydney", dateFormat: "DD/MM/YYYY" };
    expect(formatDate("2024-03-06", sydney)).toBe("06/03/2024");
  });

  it("does not roll the year over on 1 January", () => {
    expect(formatDate("2026-01-01", chicago("YYYY-MM-DD"))).toBe("2026-01-01");
  });

  it("uses the named month for the MON formats", () => {
    expect(formatDate("2024-03-06", chicago("DD-MON-YYYY"))).toBe("06-MAR-2024");
    expect(formatDate("2024-12-31", chicago("MON-DD-YYYY"))).toBe("DEC-31-2024");
  });
});

describe("formatDate with a timestamp", () => {
  it("still converts an instant to the company timezone", () => {
    // 03:00 UTC on the 6th is still the 5th in Chicago — that conversion is
    // right for a timestamp and must survive the date-only fix.
    expect(formatDate("2024-03-06T03:00:00Z", chicago("DD/MM/YYYY"))).toBe("05/03/2024");
  });
});

describe("dateIsoInZone", () => {
  it("gives the day a timestamp falls on in the company timezone, not in UTC", () => {
    // Midnight in Chicago is 05:00/06:00 UTC; the date input must show the 6th.
    expect(dateIsoInZone("2026-11-06T06:00:00Z", "America/Chicago")).toBe("2026-11-06");
    // 03:00 UTC on the 6th is still the 5th in Chicago — iso.slice(0, 10) got this wrong.
    expect(dateIsoInZone("2026-11-06T03:00:00Z", "America/Chicago")).toBe("2026-11-05");
  });
});
