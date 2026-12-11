// ── App-wide formatting utilities ─────────────────────────────────────────────
//
// Pure functions — no React deps. All accept an AppSettings object so they
// can be used outside of React components (e.g. in report generators).
//
// Timezone-aware date extraction uses Intl.DateTimeFormat.formatToParts()
// which is supported in all modern browsers and Node 12+.

export type AppSettings = {
  timezone: string;        // IANA tz string, e.g. "America/Chicago"
  language: string;        // BCP-47-ish, e.g. "en_US" or "en-US"
  dateFormat: string;      // "MM/DD/YYYY" | "DD/MM/YYYY" | "YYYY-MM-DD" | "DD-MON-YYYY" | "MON-DD-YYYY"
  numberFormat: string;    // "1,000.00" | "1.000,00" | "1 000.00"
  decimalAccuracy: number; // decimal places for all amount fields, e.g. 2
};

export const DEFAULT_SETTINGS: AppSettings = {
  timezone: "America/Chicago",
  language: "en_US",
  dateFormat: "MM/DD/YYYY",
  numberFormat: "1,000.00",
  decimalAccuracy: 2,
};

// ── Internal helpers ──────────────────────────────────────────────────────────

/** Normalize "en_US" → "en-US" for Intl APIs */
function toIntlLocale(lang: string): string {
  return lang.replace("_", "-");
}

/** Map the admin's numberFormat choice to the closest Intl locale */
const NUMBER_FORMAT_LOCALE: Record<string, string> = {
  "1,000.00": "en-US",
  "1.000,00": "de-DE",
  "1 000.00": "fr-FR",
};

/**
 * Extract date parts (month, day, year) from an ISO string respecting the
 * configured timezone. Returns a plain object so callers can reassemble
 * in any order.
 */
function extractDateParts(
  date: Date,
  timezone: string,
): { month: string; day: string; year: string; monthAbbr: string } {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);

  const map: Record<string, string> = {};
  for (const part of parts) map[part.type] = part.value;

  // Three-letter month abbreviation, upper-cased, for the "MON" formats
  // (e.g. "SEP") — a second Intl call since "2-digit" and "short" month
  // styles can't be requested together in one formatToParts() pass.
  const monthAbbr = new Intl.DateTimeFormat("en-US", {
    timeZone: timezone,
    month: "short",
  })
    .format(date)
    .toUpperCase();

  return {
    month: map.month ?? "",
    day: map.day ?? "",
    year: map.year ?? "",
    monthAbbr,
  };
}

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * The parts of a calendar date as written, with no timezone applied.
 *
 * A date with no time component is not an instant, so it has no timezone to
 * convert from. `new Date("2024-03-06")` reads it as UTC midnight, and
 * converting that to America/Chicago gives 5 March — every date-only value a
 * day early anywhere west of Greenwich.
 */
function dateOnlyParts(
  year: string,
  month: string,
  day: string,
): { month: string; day: string; year: string; monthAbbr: string } {
  const monthAbbr = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short" })
    .format(new Date(Date.UTC(Number(year), Number(month) - 1, Number(day))))
    .toUpperCase();
  return { month, day, year, monthAbbr };
}

// ── Public formatters ─────────────────────────────────────────────────────────

/**
 * Format a date using the admin-configured format.
 *
 * A date-only string ("2026-04-10") is printed as the date it names. A full
 * timestamp is converted to the configured timezone first.
 *
 * Example outputs: "04/10/2026" | "10/04/2026" | "2026-04-10" | "10-APR-2026" | "APR-10-2026"
 */
export function formatDate(iso: string, settings: AppSettings): string {
  const dateOnly = DATE_ONLY.exec(iso);
  const { month, day, year, monthAbbr } = dateOnly
    ? dateOnlyParts(dateOnly[1], dateOnly[2], dateOnly[3])
    : extractDateParts(new Date(iso), settings.timezone);

  switch (settings.dateFormat) {
    case "DD/MM/YYYY":  return `${day}/${month}/${year}`;
    case "YYYY-MM-DD":  return `${year}-${month}-${day}`;
    case "DD-MON-YYYY": return `${day}-${monthAbbr}-${year}`;
    case "MON-DD-YYYY": return `${monthAbbr}-${day}-${year}`;
    default:            return `${month}/${day}/${year}`;
  }
}

/**
 * Format a full ISO timestamp to date + time in the configured timezone.
 *
 * Example: "04/10/2026, 02:30 PM"
 */
export function formatDateTime(iso: string, settings: AppSettings): string {
  const date = new Date(iso);
  const locale = toIntlLocale(settings.language);
  const { month, day, year, monthAbbr } = extractDateParts(date, settings.timezone);

  const timePart = new Intl.DateTimeFormat(locale, {
    timeZone: settings.timezone,
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);

  let datePart: string;
  switch (settings.dateFormat) {
    case "DD/MM/YYYY":  datePart = `${day}/${month}/${year}`; break;
    case "YYYY-MM-DD":  datePart = `${year}-${month}-${day}`; break;
    case "DD-MON-YYYY": datePart = `${day}-${monthAbbr}-${year}`; break;
    case "MON-DD-YYYY": datePart = `${monthAbbr}-${day}-${year}`; break;
    default:            datePart = `${month}/${day}/${year}`;
  }

  return `${datePart}, ${timePart}`;
}

/**
 * Format a Date object as a clock time string in the configured timezone.
 * Used by the Topbar clock.
 *
 * Example: "02:30 PM"
 */
export function formatTime(date: Date, settings: AppSettings): string {
  return new Intl.DateTimeFormat(toIntlLocale(settings.language), {
    timeZone: settings.timezone,
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

/**
 * Format a Date object as an abbreviated date for compact displays.
 * Respects the configured timezone. Always uses "Mon DD" style regardless
 * of dateFormat (this is for UI chrome like the Topbar, not data tables).
 *
 * Example: "Apr 10"
 */
export function formatShortDate(date: Date, settings: AppSettings): string {
  return new Intl.DateTimeFormat(toIntlLocale(settings.language), {
    timeZone: settings.timezone,
    month: "short",
    day: "numeric",
  }).format(date);
}

/**
 * Format a number using the admin-configured thousands/decimal separator style.
 *
 * Pass Intl.NumberFormatOptions to override defaults (e.g. for currency).
 */
export function formatNumber(
  n: number,
  settings: AppSettings,
  opts?: Intl.NumberFormatOptions,
): string {
  const locale = NUMBER_FORMAT_LOCALE[settings.numberFormat] ?? "en-US";
  return new Intl.NumberFormat(locale, opts).format(n);
}

/**
 * Today's date as `YYYY-MM-DD` in the company time zone — the date the header
 * clock shows. Use it for `max` on past-only date inputs (received, occurred,
 * completed…) and for "is this overdue" (QA common bugs CB-02/CB-03), never
 * `new Date().toISOString().slice(0, 10)`, which is today in UTC.
 */
export function todayIsoInZone(timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  return parts; // en-CA formats as YYYY-MM-DD
}

/**
 * The calendar day (`YYYY-MM-DD`) a timestamp falls on in `timezone` — the
 * value for an `<input type="date">` showing a stored timestamp. Never
 * `iso.slice(0, 10)`, which is the day in UTC.
 */
export function dateIsoInZone(iso: string, timezone: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(iso));
}

/** True when a due date (`YYYY-MM-DD` or ISO timestamp) is before today in `timezone`. */
export function isPastDue(due: string | null | undefined, timezone: string): boolean {
  if (!due) return false;
  const dueDay = DATE_ONLY.test(due)
    ? due
    : new Intl.DateTimeFormat("en-CA", {
        timeZone: timezone,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(new Date(due));
  return dueDay < todayIsoInZone(timezone);
}
