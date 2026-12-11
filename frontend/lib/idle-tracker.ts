/**
 * Idle tracking for the session limits (backend `auth/session_limits.py`,
 * configured per environment by `SESSION_IDLE_TIMEOUT_MINUTES`,
 * `SESSION_IDLE_WARNING_SECONDS` and `SESSION_MAX_HOURS`).
 *
 * Only a person counts as activity: keyboard, mouse, touch, scroll. Polling,
 * the event stream and the timer refresh never do, which is why this listens
 * to input rather than watching requests.
 *
 * The time of the last activity lives in `localStorage`, so activity in any
 * tab of the browser keeps every tab signed in, and every tab reaches the
 * limit together.
 */

const ACTIVITY_KEY = "kamilora:last-activity";
const SIGNED_OUT_KEY = "kamilora:signed-out";
const LIMIT_SIGNOUT_KEY = "kamilora:limit-signout-at";

// localStorage is written at most this often; pointermove fires constantly.
const WRITE_EVERY_MS = 5_000;
// While an operation holds the session (an upload, an AI answer), it is
// marked active this often.
const HOLD_TICK_MS = 30_000;

let lastLocal = Date.now();
let lastWritten = 0;
let holds = 0;
let holdTimer: ReturnType<typeof setInterval> | null = null;

function readNumber(key: string): number {
  try {
    const value = Number(window.localStorage.getItem(key));
    return Number.isFinite(value) ? value : 0;
  } catch {
    return 0;
  }
}

function write(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Private mode / storage full: this tab still tracks its own activity.
  }
}

/** Record activity now. */
export function markActivity(now: number = Date.now()): void {
  if (now > lastLocal) lastLocal = now;
  if (now - lastWritten >= WRITE_EVERY_MS) {
    lastWritten = now;
    write(ACTIVITY_KEY, String(now));
  }
}

/** Start counting afresh, e.g. right after signing in. */
export function resetActivity(now: number = Date.now()): void {
  lastLocal = now;
  lastWritten = 0;
  markActivity(now);
}

/** The latest activity in any tab of this browser (ms since epoch). */
export function lastActivity(): number {
  return Math.max(lastLocal, readNumber(ACTIVITY_KEY));
}

/** Keep the session counted as active while a long operation runs (an
 *  upload, an AI answer streaming), so nobody is signed out mid-way. Call the
 *  returned function when it ends; calling it twice is harmless. */
export function holdActivity(): () => void {
  holds += 1;
  markActivity();
  if (holdTimer === null && typeof window !== "undefined") {
    holdTimer = setInterval(() => markActivity(), HOLD_TICK_MS);
  }
  let released = false;
  return () => {
    if (released) return;
    released = true;
    holds = Math.max(0, holds - 1);
    markActivity();
    if (holds === 0 && holdTimer !== null) {
      clearInterval(holdTimer);
      holdTimer = null;
    }
  };
}

const INPUT_EVENTS = [
  "keydown",
  "pointerdown",
  "pointermove",
  "wheel",
  "touchstart",
  "scroll",
] as const;

/** Listen for input on this page. Returns the cleanup. Coming back to the tab
 *  (visibilitychange) is deliberately not activity: a hidden tab's timers are
 *  throttled, so the idle check has to run before anything can extend it. */
export function startIdleTracking(): () => void {
  if (typeof window === "undefined") return () => {};
  const onInput = () => markActivity();
  for (const event of INPUT_EVENTS) {
    window.addEventListener(event, onInput, { capture: true, passive: true });
  }
  return () => {
    for (const event of INPUT_EVENTS) {
      window.removeEventListener(event, onInput, { capture: true });
    }
  };
}

/** Milliseconds since epoch at which the session must end (the `sxp` claim
 *  of the access token, SESSION_MAX_HOURS), or null when there is none. */
export function sessionEndFromToken(token: string | null | undefined): number | null {
  if (!token) return null;
  try {
    const payload = JSON.parse(atob(token.split(".")[1]));
    return typeof payload.sxp === "number" ? payload.sxp * 1000 : null;
  } catch {
    return null;
  }
}

/** Every open tab reaches the limit at once; the first one to get here tells
 *  the server, the rest follow the logout broadcast. */
export function claimLimitSignOut(now: number = Date.now()): boolean {
  if (now - readNumber(LIMIT_SIGNOUT_KEY) < 10_000) return false;
  write(LIMIT_SIGNOUT_KEY, String(now));
  return true;
}

export type SignedOutNote = {
  reason: "idle" | "max_age";
  minutes?: number;
  hours?: number;
  at: number;
};

/** Leave a note for the login page saying why the user was signed out. In
 *  localStorage, so a sibling tab that followed the broadcast shows it too. */
export function noteSignedOut(note: Omit<SignedOutNote, "at">): void {
  write(SIGNED_OUT_KEY, JSON.stringify({ ...note, at: Date.now() }));
}

/** The note, if one was left in the last few minutes. Read once: cleared. */
export function takeSignedOutNote(now: number = Date.now()): SignedOutNote | null {
  try {
    const raw = window.localStorage.getItem(SIGNED_OUT_KEY);
    if (!raw) return null;
    window.localStorage.removeItem(SIGNED_OUT_KEY);
    const note = JSON.parse(raw) as SignedOutNote;
    if (note.reason !== "idle" && note.reason !== "max_age") return null;
    return now - note.at < 5 * 60_000 ? note : null;
  } catch {
    return null;
  }
}

export function signedOutMessage(note: SignedOutNote): string {
  if (note.reason === "idle") {
    return note.minutes
      ? `You were signed out after ${note.minutes} minutes of inactivity.`
      : "You were signed out after a period of inactivity.";
  }
  return note.hours
    ? `Your session reached its ${note.hours}-hour limit. Sign in again.`
    : "Your session reached its time limit. Sign in again.";
}
