"use client";

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  CalendarClock,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Maximize,
  Minimize,
  Pause,
  Play,
  Timer,
  Users,
} from "lucide-react";
import { differenceInCalendarDays, format, parseISO } from "date-fns";

import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  getTodayActivityDashboard,
  type TodayActivityItem,
  type TodayActivityPerson,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

const CARDS_PER_SLIDE = 6;
/** How long each page of cards stays up before the board flips to the next —
 * long enough to find your own row from across the room, like an airport
 * departures board. The default; each screen can pick its own (below). */
const DEFAULT_ROTATE_SECONDS = 40;
const ROTATE_OPTIONS = [15, 30, 40, 60, 90, 120, 180, 300];

// Per-screen page speed, kept in this browser's localStorage: each wall
// monitor is its own browser, so one screen's choice never changes another's.
// Read through useSyncExternalStore so the server render (no localStorage)
// uses the default without a hydration mismatch, and a change applies at once.
const ROTATE_STORAGE_KEY = "facility.todayActivity.rotateSeconds";
const rotateListeners = new Set<() => void>();
/** The last choice made on this page — what applies even when storage is
 * blocked and the write above silently fails. */
let memoryRotateSeconds: number | null = null;

function readRotateSeconds(): number {
  try {
    const stored = Number(window.localStorage.getItem(ROTATE_STORAGE_KEY));
    return ROTATE_OPTIONS.includes(stored) ? stored : DEFAULT_ROTATE_SECONDS;
  } catch {
    return DEFAULT_ROTATE_SECONDS;
  }
}

function writeRotateSeconds(seconds: number) {
  try {
    window.localStorage.setItem(ROTATE_STORAGE_KEY, String(seconds));
  } catch {
    // Storage blocked (private mode, kiosk policy) — the choice still applies
    // until reload via the listeners below; it just isn't remembered.
  }
  memoryRotateSeconds = seconds;
  rotateListeners.forEach((listener) => listener());
}

function subscribeRotate(listener: () => void) {
  rotateListeners.add(listener);
  return () => rotateListeners.delete(listener);
}

function useRotateSeconds(): number {
  return useSyncExternalStore(
    subscribeRotate,
    () => memoryRotateSeconds ?? readRotateSeconds(),
    () => DEFAULT_ROTATE_SECONDS,
  );
}

function rotateLabel(seconds: number): string {
  if (seconds < 60) return `${seconds} sec`;
  const minutes = seconds / 60;
  return `${minutes} min`;
}
/** "Starting soon" window — the board's equivalent of "Boarding". */
const STARTING_SOON_MS = 30 * 60_000;
const REFRESH_MS = 60_000;

const DEFAULT_BG = "var(--muted)";
const DEFAULT_FG = "var(--foreground)";

type Rgb = [number, number, number];

const DARK_TEXT: Rgb = [0x1a, 0x1a, 0x1a];
const LIGHT_TEXT: Rgb = [0xff, 0xff, 0xff];
/** WCAG AAA (7:1) for the main text, so the card's secondary lines — drawn
 * at 85% opacity — still clear AA's 4.5:1 on mid-tone colours (checked
 * against greens, blues, greys, oranges and pinks). */
const MIN_CONTRAST = 7;

function parseHex(hex: string): Rgb | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return null;
  const value = parseInt(m[1], 16);
  return [(value >> 16) & 0xff, (value >> 8) & 0xff, value & 0xff];
}

function toHex([r, g, b]: Rgb): string {
  return `#${[r, g, b].map((c) => Math.round(c).toString(16).padStart(2, "0")).join("")}`;
}

function luminance([r, g, b]: Rgb): number {
  const lin = (c: number) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrast(a: Rgb, b: Rgb): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

function mix(color: Rgb, toward: Rgb, amount: number): Rgb {
  return color.map((c, i) => c + (toward[i] - c) * amount) as Rgb;
}

/** Background + text colours for a study-coloured card that stay readable.
 *
 * The text colour is whichever of dark/white contrasts more with the study
 * colour (an actual WCAG contrast ratio — a plain brightness cut-off picked
 * white text on mid-tone pinks and yellows). When even the better one falls
 * short of AA, the background is nudged darker (under white text) or lighter
 * (under dark text) in small steps until it passes, so the card keeps the
 * study's hue but its text stays legible. */
function readableCardColors(
  hex: string,
): { bg: string; fg: string; border: string | undefined } | null {
  const base = parseHex(hex);
  if (!base) return null;
  const useLight = contrast(base, LIGHT_TEXT) >= contrast(base, DARK_TEXT);
  const text = useLight ? LIGHT_TEXT : DARK_TEXT;
  const toward: Rgb = useLight ? [0, 0, 0] : [255, 255, 255];
  let bg = base;
  for (let step = 1; step <= 10 && contrast(bg, text) < MIN_CONTRAST; step++) {
    bg = mix(base, toward, step * 0.06);
  }
  // A very pale study colour would melt into the light page behind the
  // card, so it gets a visible outline.
  const border = luminance(bg) > 0.8 ? "rgba(0, 0, 0, 0.18)" : undefined;
  return { bg: toHex(bg), fg: toHex(text), border };
}

function useNow(intervalMs: number) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

function timeRange(item: TodayActivityItem) {
  return `${format(parseISO(item.scheduled_start), "h:mm a")} – ${format(parseISO(item.scheduled_end), "h:mm a")}`;
}

/** What kind of activity this is, in words — shown above the title. */
function activityKindLabel(item: TodayActivityItem): string {
  if (item.kind === "task") return "Scheduled task";
  return item.child_task_kind === "blood_collection"
    ? "Follow-up task · Blood collection"
    : "Follow-up task";
}

/** "Oct 13 – Oct 20 · day 3 of 8" — where today's activity sits in the booking. */
function reservationWindow(item: TodayActivityItem): string | null {
  if (!item.checkin_date || !item.checkout_date) return null;
  const checkin = parseISO(item.checkin_date);
  const checkout = parseISO(item.checkout_date);
  const range = `${format(checkin, "MMM d")} – ${format(checkout, "MMM d")}`;
  const totalDays = differenceInCalendarDays(checkout, checkin) + 1;
  const dayNo = differenceInCalendarDays(parseISO(item.scheduled_start), checkin) + 1;
  return dayNo >= 1 && dayNo <= totalDays ? `${range} · day ${dayNo} of ${totalDays}` : range;
}

function DetailRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-[11px] font-semibold uppercase tracking-wide opacity-85 pt-0.5">{label}</dt>
      <dd className="min-w-0 truncate">{children}</dd>
    </>
  );
}

type BoardStatus = { label: string; dot: string; pulse?: boolean };

/** Live, airport-board style status for an activity at `now`. */
function boardStatus(item: TodayActivityItem, now: Date): BoardStatus {
  if (item.is_completed) {
    const by = item.completed_by_name ? ` by ${item.completed_by_name}` : "";
    const at = item.completed_at ? ` · ${format(parseISO(item.completed_at), "h:mm a")}` : "";
    return { label: `Completed${by}${at}`, dot: "bg-emerald-500" };
  }
  const start = parseISO(item.scheduled_start).getTime();
  const end = parseISO(item.scheduled_end).getTime();
  const t = now.getTime();
  if (t >= end) return { label: "Ended · not marked done", dot: "bg-rose-500" };
  if (t >= start) return { label: "In progress", dot: "bg-blue-500", pulse: true };
  const minutes = Math.ceil((start - t) / 60_000);
  const inText =
    minutes >= 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes} min`;
  return start - t <= STARTING_SOON_MS
    ? { label: `Starting soon · in ${inText}`, dot: "bg-amber-500", pulse: true }
    : { label: `Upcoming · in ${inText}`, dot: "bg-slate-400" };
}

/** Drawn on its own solid chip so it reads the same on every study colour. */
function StatusChip({ status }: { status: BoardStatus }) {
  return (
    <span className="flex shrink-0 items-center gap-1.5 rounded-full bg-card/95 px-2.5 py-1 text-[11px] font-semibold text-foreground shadow-sm">
      <span className="relative flex size-2">
        {status.pulse && (
          <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-75", status.dot)} />
        )}
        <span className={cn("relative inline-flex size-2 rounded-full", status.dot)} />
      </span>
      {status.label}
    </span>
  );
}

/** One activity, fully explained — shared by this kiosk and the My Tasks
 * card view. `footer` lets a caller add its own row under the time (My Tasks
 * puts the "Assigned to you" badge and the Mark complete button there). */
export function ActivityCard({
  item,
  footer,
  now,
  className,
  style,
}: {
  item: TodayActivityItem;
  footer?: React.ReactNode;
  /** When given, the card shows a live status chip (Upcoming / Starting soon /
   * In progress / Completed / Ended) for this moment — the kiosk passes its
   * ticking clock. */
  now?: Date;
  className?: string;
  style?: React.CSSProperties;
}) {
  const colors = item.color ? readableCardColors(item.color) : null;
  const bg = colors?.bg ?? DEFAULT_BG;
  const fg = colors?.fg ?? DEFAULT_FG;
  const borderColor = colors?.border;
  const bookingWindow = reservationWindow(item);
  const testSystems =
    item.test_system_count != null
      ? `${item.test_system_count} ${item.species_name ?? `test system${item.test_system_count === 1 ? "" : "s"}`}`
      : item.species_name;
  return (
    <div
      className={cn(
        "flex flex-col rounded-2xl border border-border/50 p-6 shadow-sm transition-opacity overflow-hidden",
        item.is_completed && "opacity-60",
        className,
      )}
      style={{ background: bg, color: fg, borderColor, ...style }}
    >
      <div className="flex items-center justify-between gap-3">
        <span className="text-[11px] font-semibold uppercase tracking-wide opacity-85">
          {activityKindLabel(item)}
        </span>
        {now ? (
          <StatusChip status={boardStatus(item, now)} />
        ) : (
          item.is_completed && (
            <span className="flex items-center gap-1 text-xs font-medium">
              <CheckCircle2 className="size-4 shrink-0" />
              {item.completed_by_name ? `Completed by ${item.completed_by_name}` : "Completed"}
              {item.completed_at && ` · ${format(parseISO(item.completed_at), "h:mm a")}`}
            </span>
          )
        )}
      </div>
      <h3 className="mt-1 text-xl font-bold leading-tight">{item.task_type_name}</h3>

      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        {item.room_name && (
          <DetailRow label="Room">
            {item.room_name}
            {item.room_type_name && <span className="opacity-85"> ({item.room_type_name})</span>}
          </DetailRow>
        )}
        {item.study_number && (
          <DetailRow label="Study">
            <span title={item.study_title ?? undefined}>
              {item.study_number}
              {item.study_title && <span className="opacity-85"> — {item.study_title}</span>}
            </span>
          </DetailRow>
        )}
        {item.reservation_no && (
          <DetailRow label="Reservation">
            {item.reservation_no}
            {bookingWindow && <span className="opacity-85"> · {bookingWindow}</span>}
          </DetailRow>
        )}
        {item.sponsor_name && <DetailRow label="Sponsor">{item.sponsor_name}</DetailRow>}
        {testSystems && <DetailRow label="Test systems">{testSystems}</DetailRow>}
      </dl>

      <PeopleList item={item} />
      <div className="mt-auto pt-4">
        <span className="font-mono text-lg font-semibold tabular-nums">{timeRange(item)}</span>
      </div>
      {footer && <div className="mt-3">{footer}</div>}
    </div>
  );
}

/** Everyone involved in the activity, each with why they're on it — the
 * organizer who created it, the staff assigned to do it, and the study team
 * from the reservation — so a passer-by can tell who to look for. */
function PeopleList({ item }: { item: TodayActivityItem }) {
  const people: TodayActivityPerson[] =
    item.people?.length > 0
      ? item.people
      : item.personnel_names.map((name) => ({ name, roles: ["Assigned to perform the task"] }));
  if (people.length === 0) {
    return (
      <p className="mt-4 flex items-center gap-1.5 text-xs opacity-85">
        <Users className="size-3.5 shrink-0" /> No one assigned yet
      </p>
    );
  }
  return (
    <div className="mt-4 flex min-h-0 flex-col gap-1">
      <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide opacity-85">
        <Users className="size-3.5 shrink-0" /> People involved
      </p>
      <ul className="flex flex-col gap-0.5 overflow-hidden text-sm">
        {people.map((person) => (
          <li key={person.name} className="flex flex-wrap items-baseline gap-x-1.5 leading-snug">
            <span className="font-medium">{person.name}</span>
            <span className="text-xs opacity-85">— {person.roles.join(", ")}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The wall-mounted "what's happening today" kiosk view — legacy parity: the
 * `facility_reservation` module's Events Dashboard client action. Unlike
 * My Tasks (one technician's own day), this is company-wide and unfiltered
 * by assignee, auto-rotating through everyone's scheduled activity so it can
 * run unattended on a monitor. */
export function TodayActivityDashboardContent() {
  const now = useNow(1_000);
  const today = format(now, "yyyy-MM-dd");
  const containerRef = useRef<HTMLDivElement>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [slide, setSlide] = useState(0);
  const [paused, setPaused] = useState(false);
  const rotateSeconds = useRotateSeconds();
  const rotateMs = rotateSeconds * 1000;
  // Only Facility Admins and Managers set the page speed — the two roles
  // holding manage_config (the same right that gates the module's
  // Configuration menu). Everyone else sees the speed but can't change it.
  const canSetSpeed = useAppPermissions("facility").has("manage_config");

  const { data, isLoading: loading, error, dataUpdatedAt } = useQuery({
    queryKey: queryKeys.facility.todayActivityDashboard(today),
    queryFn: () => getTodayActivityDashboard(today),
    refetchInterval: REFRESH_MS,
  });

  const items = useMemo(() => data?.items ?? [], [data]);
  const slides = useMemo(() => {
    const chunks: TodayActivityItem[][] = [];
    for (let i = 0; i < items.length; i += CARDS_PER_SLIDE) {
      chunks.push(items.slice(i, i + CARDS_PER_SLIDE));
    }
    return chunks.length > 0 ? chunks : [[]];
  }, [items]);

  // No effect resets `slide` when the slide count changes — rendering always
  // clamps it (Math.min below), and the rotation/manual handlers below wrap
  // with `% slides.length`, so a stale index self-corrects within one tick
  // without ever needing a synchronous setState-in-effect.
  // One timeout per page rather than a free-running interval: moving to a
  // page by hand (arrows/dots), resuming from pause, or changing the speed
  // restarts the page's full time, so the countdown bar and the actual flip always agree. There is
  // deliberately no pause-on-hover — on a wall display in fullscreen the
  // mouse just sits over the board, which used to freeze it on page one.
  const pageCount = slides.length;
  const currentSlide = Math.min(slide, pageCount - 1);
  useEffect(() => {
    if (paused || pageCount <= 1) return;
    const id = setTimeout(() => setSlide((s) => (s + 1) % pageCount), rotateMs);
    return () => clearTimeout(id);
  }, [paused, pageCount, currentSlide, rotateMs]);

  useEffect(() => {
    function onFullscreenChange() {
      setIsFullscreen(document.fullscreenElement === containerRef.current);
    }
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
  }, []);

  async function toggleFullscreen() {
    if (document.fullscreenElement) {
      await document.exitFullscreen();
    } else {
      await containerRef.current?.requestFullscreen();
    }
  }

  return (
    <div
      ref={containerRef}
      className={cn(
        "flex h-full flex-col",
        isFullscreen && "bg-background p-6",
      )}
    >
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">
            Today&apos;s Activity
          </h1>
        </div>
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <CalendarClock className="size-3.5" />
            {format(now, "EEEE, MMMM d · h:mm:ss a")}
          </div>
          {canSetSpeed ? (
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Timer className="size-3.5" />
              <span className="sr-only sm:not-sr-only">Change page every</span>
              <select
                value={rotateSeconds}
                onChange={(e) => writeRotateSeconds(Number(e.target.value))}
                title="How long each page stays up — saved for this screen"
                className="h-7 rounded-lg border border-border bg-card px-2 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              >
                {ROTATE_OPTIONS.map((seconds) => (
                  <option key={seconds} value={seconds}>
                    {rotateLabel(seconds)}
                    {seconds === DEFAULT_ROTATE_SECONDS ? " (default)" : ""}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <span
              className="flex items-center gap-1.5 text-xs text-muted-foreground"
              title="Set by a Facility Admin or Manager on this screen"
            >
              <Timer className="size-3.5" />
              Page every {rotateLabel(rotateSeconds)}
            </span>
          )}
          {pageCount > 1 && (
            <button
              onClick={() => setPaused((p) => !p)}
              aria-pressed={paused}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              {paused ? <Play className="size-3.5" /> : <Pause className="size-3.5" />}
              {paused ? "Resume" : "Pause"}
            </button>
          )}
          <button
            onClick={() => void toggleFullscreen()}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            {isFullscreen ? <Minimize className="size-3.5" /> : <Maximize className="size-3.5" />}
            {isFullscreen ? "Exit Fullscreen" : "Fullscreen"}
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-hidden p-5">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}

        {!loading && items.length === 0 && !error ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
            <CalendarClock className="size-14 text-primary/20" />
            <p className="text-lg font-semibold text-foreground">Nothing scheduled today</p>
            <p className="text-sm text-muted-foreground">
              Confirmed reservations and scheduled tasks for {format(now, "MMMM d")} will appear here.
            </p>
          </div>
        ) : (
          <div className="flex h-full flex-col gap-4">
            <div className="grid flex-1 grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 auto-rows-fr">
              {loading
                ? Array.from({ length: CARDS_PER_SLIDE }).map((_, i) => (
                    <div key={i} className="animate-pulse rounded-2xl bg-muted" />
                  ))
                : slides[currentSlide].map((item, i) => (
                    // Keyed by page so every page change remounts the cards
                    // and replays the split-flap flip, staggered left to right.
                    <ActivityCard
                      key={`${currentSlide}-${item.id}`}
                      item={item}
                      now={now}
                      className="animate-board-flip"
                      style={{ animationDelay: `${i * 90}ms` }}
                    />
                  ))}
            </div>

            {!loading && pageCount > 1 && (
              <div className="flex shrink-0 flex-col items-center gap-2">
                <div className="flex items-center justify-center gap-3">
                  <button
                    onClick={() => setSlide((s) => (s - 1 + pageCount) % pageCount)}
                    aria-label="Previous page"
                    className="flex items-center justify-center size-8 rounded-full border border-border text-muted-foreground hover:bg-muted/50 hover:text-foreground transition-colors"
                  >
                    <ChevronLeft className="size-4" />
                  </button>
                  <div className="flex items-center gap-1.5">
                    {slides.map((_, i) => (
                      <button
                        key={i}
                        onClick={() => setSlide(i)}
                        aria-label={`Page ${i + 1}`}
                        className={cn(
                          "size-2 rounded-full transition-colors",
                          i === currentSlide ? "bg-primary" : "bg-muted-foreground/30 hover:bg-muted-foreground/60",
                        )}
                      />
                    ))}
                  </div>
                  <button
                    onClick={() => setSlide((s) => (s + 1) % pageCount)}
                    aria-label="Next page"
                    className="flex items-center justify-center size-8 rounded-full border border-border text-muted-foreground hover:bg-muted/50 hover:text-foreground transition-colors"
                  >
                    <ChevronRight className="size-4" />
                  </button>
                  <span className="text-xs font-medium tabular-nums text-muted-foreground">
                    Page {currentSlide + 1} of {pageCount}
                    {paused && " · paused"}
                  </span>
                </div>
                {/* Countdown to the next page. Re-keyed on page change and on
                    resume so it restarts in step with the rotation timer. */}
                <div className="h-1 w-48 overflow-hidden rounded-full bg-muted">
                  {!paused && (
                    <div
                      key={`${currentSlide}-${pageCount}-${rotateMs}`}
                      className="animate-board-countdown h-full w-full rounded-full bg-primary/70"
                      style={{ animationDuration: `${rotateMs}ms` }}
                    />
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {!loading && dataUpdatedAt > 0 && (
        <div className="shrink-0 border-t border-border px-5 py-2 text-center text-[11px] text-muted-foreground">
          {items.length} {items.length === 1 ? "activity" : "activities"} today · updated{" "}
          {format(dataUpdatedAt, "h:mm:ss a")}
        </div>
      )}
    </div>
  );
}
