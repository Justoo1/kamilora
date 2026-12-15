/**
 * Words for an event's two yes/no states, used by the list, its filters and
 * the form so they always agree (CB-17).
 */

import type { EventListItem } from "@/lib/website";

export const EVENT_PUBLISHED_LABELS = {
  yes: "On the site",
  no: "Not on the site",
} as const;

export type EventWhen = "upcoming" | "past";
export const EVENT_WHEN_LABELS: Record<EventWhen, string> = {
  upcoming: "Upcoming",
  past: "Past",
};

export const publishedLabel = (isPublished: boolean) =>
  isPublished ? EVENT_PUBLISHED_LABELS.yes : EVENT_PUBLISHED_LABELS.no;

/**
 * When an event is, in words: "12/03/2026, 09:00 to 11:30",
 * "12/03/2026 to 14/03/2026", "12/03/2026 (all day)". Dates go through the
 * company's date format; the times are the clock times typed for the event,
 * which are already in the company's time.
 */
export function eventWhenText(
  event: Pick<EventListItem, "is_all_day" | "start_date" | "end_date" | "start_time" | "end_time">,
  formatDate: (iso: string) => string,
): string {
  const start = formatDate(event.start_date);
  const manyDays = Boolean(event.end_date && event.end_date !== event.start_date);
  const timed = !event.is_all_day && Boolean(event.start_time);
  if (!manyDays) {
    if (!timed) return `${start} (all day)`;
    return event.end_time ? `${start}, ${event.start_time} to ${event.end_time}` : `${start}, ${event.start_time}`;
  }
  const end = formatDate(event.end_date!);
  if (!timed) return `${start} to ${end}`;
  return `${start}, ${event.start_time} to ${end}${event.end_time ? `, ${event.end_time}` : ""}`;
}
