/**
 * Helpers for drawing the public site: social networks and dates in words. No app or browser
 * imports, so server components can use them.
 */

import type { PublicEventCard } from "@/lib/website";

export const SOCIAL_NETWORKS = [
  "facebook", "instagram", "x", "youtube", "linkedin", "tiktok", "whatsapp",
] as const; // prettier-ignore
export type SocialNetwork = (typeof SOCIAL_NETWORKS)[number];
export const SOCIAL_LABELS: Record<SocialNetwork, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
  x: "X",
  youtube: "YouTube",
  linkedin: "LinkedIn",
  tiktok: "TikTok",
  whatsapp: "WhatsApp",
};

// ── Dates on the site ─────────────────────────────────────────────────────────
// The public site has no signed-in user and so no company date format: it
// writes dates out in words, in the site's own time zone.

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const DAY_SHORT = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

/** "14 March 2030" for an ISO date ("2030-03-14"), which has no time zone. */
export function siteDate(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? iso : DAY.format(d);
}

/** { day: "14", month: "Mar" } for the date badge on an event. */
export function siteDayMonth(iso: string): { day: string; month: string } {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return { day: "", month: "" };
  const [day, month] = DAY_SHORT.format(d).split(" ");
  return { day, month };
}

/** "14 March 2030" for a moment, read in the site's time zone. */
export function siteDateOf(isoDateTime: string, timeZone: string): string {
  const d = new Date(isoDateTime);
  if (Number.isNaN(d.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone }).format(d);
  } catch {
    return DAY.format(d);
  }
}

/** "09:00" → "9:00 am". */
export function siteTime(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return hhmm;
  const hour = h % 12 === 0 ? 12 : h % 12;
  return `${hour}:${String(m).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`;
}

/** "14 March 2030, 9:00 am to 12:30 pm" / "14 to 16 March 2030". */
export function eventWhen(e: Pick<PublicEventCard, "is_all_day" | "start_date" | "end_date" | "start_time" | "end_time">): string {
  const sameDay = !e.end_date || e.end_date === e.start_date;
  if (sameDay) {
    if (e.is_all_day || !e.start_time) return siteDate(e.start_date);
    const times = e.end_time ? `${siteTime(e.start_time)} to ${siteTime(e.end_time)}` : siteTime(e.start_time);
    return `${siteDate(e.start_date)}, ${times}`;
  }
  const start = e.is_all_day || !e.start_time ? siteDate(e.start_date) : `${siteDate(e.start_date)}, ${siteTime(e.start_time)}`;
  const end = e.is_all_day || !e.end_time ? siteDate(e.end_date!) : `${siteDate(e.end_date!)}, ${siteTime(e.end_time)}`;
  return `${start} to ${end}`;
}
