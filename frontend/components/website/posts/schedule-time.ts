/**
 * A date and a clock time typed in the company's time zone, turned into the
 * instant they name (an ISO string with that zone's offset), and back. The
 * browser's own zone plays no part: someone in London scheduling for a school
 * in Nairobi types Nairobi time.
 */

const pad = (n: number) => String(n).padStart(2, "0");

/** The wall clock in `timeZone` at `instant`, read as if it were UTC (ms). */
function wallClockMs(instant: number, timeZone: string): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(new Date(instant));
  const map: Record<string, number> = {};
  for (const part of parts) if (part.type !== "literal") map[part.type] = Number(part.value);
  return Date.UTC(map.year, map.month - 1, map.day, map.hour % 24, map.minute, map.second);
}

/** Minutes `timeZone` is ahead of UTC at `instant`. */
function offsetMinutes(instant: number, timeZone: string): number {
  return Math.round((wallClockMs(instant, timeZone) - Math.floor(instant / 1000) * 1000) / 60000);
}

/**
 * "2026-03-09" + "08:30" in `timeZone` → "2026-03-09T08:30:00+03:00".
 *
 * Null when the pair is not a real time there: a malformed value, or an hour
 * the clocks skip when they go forward. An hour that happens twice (clocks
 * going back) gives the first of the two.
 */
export function zonedToIso(date: string, time: string, timeZone: string): string | null {
  const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  const t = /^(\d{2}):(\d{2})$/.exec(time);
  if (!d || !t) return null;
  const wall = Date.UTC(Number(d[1]), Number(d[2]) - 1, Number(d[3]), Number(t[1]), Number(t[2]));
  if (Number.isNaN(wall)) return null;

  let found: { instant: number; offset: number } | null = null;
  try {
    // The offset depends on the instant, which depends on the offset: try the
    // offset on each side of a possible clock change and keep what round-trips.
    const day = 24 * 60 * 60 * 1000;
    const candidates = [offsetMinutes(wall - day, timeZone), offsetMinutes(wall + day, timeZone)];
    for (const offset of candidates) {
      const instant = wall - offset * 60000;
      if (wallClockMs(instant, timeZone) === wall && (found === null || instant < found.instant)) {
        found = { instant, offset };
      }
    }
  } catch {
    return null; // not a time zone this browser knows
  }
  if (!found) return null;

  const sign = found.offset < 0 ? "-" : "+";
  const abs = Math.abs(found.offset);
  return `${date}T${time}:00${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

/** An instant as the date and time inputs show it in `timeZone`. */
export function isoToZoned(iso: string, timeZone: string): { date: string; time: string } {
  const instant = new Date(iso).getTime();
  if (Number.isNaN(instant)) return { date: "", time: "" };
  const wall = new Date(wallClockMs(instant, timeZone));
  return {
    date: `${wall.getUTCFullYear()}-${pad(wall.getUTCMonth() + 1)}-${pad(wall.getUTCDate())}`,
    time: `${pad(wall.getUTCHours())}:${pad(wall.getUTCMinutes())}`,
  };
}

/** True when `iso` is later than now (or than `now`, for tests). */
export function isInFuture(iso: string, now: number = Date.now()): boolean {
  return new Date(iso).getTime() > now;
}
