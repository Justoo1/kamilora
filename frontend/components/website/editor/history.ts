/**
 * Undo and redo for the page editor: a plain list of earlier and later
 * states of the page's blocks. Typing in one field arrives as many small
 * changes; those made in quick succession under the same key are kept as
 * one step, so Undo takes back the sentence, not the last letter.
 */

export interface History<T> {
  past: T[];
  present: T;
  future: T[];
  /** What the last change was to, and when, for joining quick edits. */
  lastKey: string | null;
  lastAt: number;
}

export const HISTORY_LIMIT = 100;
export const JOIN_WINDOW_MS = 1200;

export function startHistory<T>(present: T): History<T> {
  return { past: [], present, future: [], lastKey: null, lastAt: 0 };
}

/**
 * A new state. `key` names what changed ("b12:heading"); a change with the
 * same key within the join window replaces the present instead of adding a
 * step. A change with no key always adds one.
 */
export function pushHistory<T>(h: History<T>, next: T, key: string | null = null, now = Date.now()): History<T> {
  if (next === h.present) return h;
  const joins = key !== null && key === h.lastKey && now - h.lastAt < JOIN_WINDOW_MS && h.past.length > 0;
  if (joins) return { ...h, present: next, future: [], lastAt: now };
  const past = [...h.past, h.present];
  if (past.length > HISTORY_LIMIT) past.shift();
  return { past, present: next, future: [], lastKey: key, lastAt: now };
}

export function undo<T>(h: History<T>): History<T> {
  if (h.past.length === 0) return h;
  const previous = h.past[h.past.length - 1];
  return { past: h.past.slice(0, -1), present: previous, future: [h.present, ...h.future], lastKey: null, lastAt: 0 };
}

export function redo<T>(h: History<T>): History<T> {
  if (h.future.length === 0) return h;
  const [next, ...rest] = h.future;
  return { past: [...h.past, h.present], present: next, future: rest, lastKey: null, lastAt: 0 };
}

/** A new starting point (after loading, restoring a version or discarding the
 *  draft): nothing before it can be undone into. */
export function resetHistory<T>(present: T): History<T> {
  return startHistory(present);
}
