/**
 * The set-up wizard's rules that need no server: a first school year to
 * suggest, its checks, and the staff rows (Phase 15c). The server checks
 * everything again.
 */

import type { InviteInput, StaffRole } from "@/lib/tenants";

export type TermRow = { name: string; start_date: string; end_date: string };
export type YearDraft = { name: string; start_date: string; end_date: string; terms: TermRow[] };

/** Countries whose school year runs with the calendar year. */
const JANUARY_YEAR = new Set(["kenya", "uganda", "tanzania", "rwanda", "south africa"]);

/**
 * A first school year to start from, near the school's real one. Only a
 * starting point: the dates are the school's to change.
 *
 * - Calendar-year countries: January to November, three terms.
 * - The United States: two semesters, August to May.
 * - Everywhere else: September to July, three terms.
 */
export function suggestYear(todayIso: string, country: string | null | undefined): YearDraft {
  const [y, m] = todayIso.split("-").map(Number);
  const place = (country ?? "").trim().toLowerCase();
  if (JANUARY_YEAR.has(place)) {
    // From August on, the year being planned is the next one.
    const year = m >= 8 ? y + 1 : y;
    return {
      name: String(year),
      start_date: `${year}-01-06`,
      end_date: `${year}-11-27`,
      terms: [
        { name: "Term 1", start_date: `${year}-01-06`, end_date: `${year}-04-03` },
        { name: "Term 2", start_date: `${year}-05-04`, end_date: `${year}-07-31` },
        { name: "Term 3", start_date: `${year}-08-31`, end_date: `${year}-11-27` },
      ],
    };
  }
  // Before June the year that is running began last autumn.
  const start = m >= 6 ? y : y - 1;
  const name = `${start}/${String((start + 1) % 100).padStart(2, "0")}`;
  if (place === "united states") {
    return {
      name,
      start_date: `${start}-08-25`,
      end_date: `${start + 1}-05-29`,
      terms: [
        { name: "Fall semester", start_date: `${start}-08-25`, end_date: `${start}-12-19` },
        { name: "Spring semester", start_date: `${start + 1}-01-12`, end_date: `${start + 1}-05-29` },
      ],
    };
  }
  return {
    name,
    start_date: `${start}-09-01`,
    end_date: `${start + 1}-07-31`,
    terms: [
      { name: "Term 1", start_date: `${start}-09-01`, end_date: `${start}-12-18` },
      { name: "Term 2", start_date: `${start + 1}-01-05`, end_date: `${start + 1}-04-02` },
      { name: "Term 3", start_date: `${start + 1}-04-20`, end_date: `${start + 1}-07-31` },
    ],
  };
}

/** Every problem with the year at once: `name`, `start_date`, `end_date`,
 *  and `terms.<i>.<field>` for a term's own. */
export function yearProblems(year: YearDraft): Record<string, string> {
  const problems: Record<string, string> = {};
  if (!year.name.trim()) problems.name = "Name is required.";
  if (!year.start_date) problems.start_date = "Start date is required.";
  if (!year.end_date) problems.end_date = "End date is required.";
  else if (year.start_date && year.end_date <= year.start_date) {
    problems.end_date = "End date must be after Start date.";
  }
  if (year.terms.length === 0) problems.terms = "Add at least one term.";
  year.terms.forEach((term, i) => {
    const key = (field: string) => `terms.${i}.${field}`;
    if (!term.name.trim()) problems[key("name")] = "Name is required.";
    if (!term.start_date) problems[key("start_date")] = "Start date is required.";
    if (!term.end_date) problems[key("end_date")] = "End date is required.";
    if (!term.start_date || !term.end_date) return;
    if (term.end_date < term.start_date) {
      problems[key("end_date")] = "End date must be on or after Start date.";
      return;
    }
    if (year.start_date && year.end_date && (term.start_date < year.start_date || term.end_date > year.end_date)) {
      problems[key("start_date")] = "The term must fall within the school year.";
      return;
    }
    const earlier = year.terms
      .slice(0, i)
      .findIndex((other) => other.start_date && other.end_date && other.start_date <= term.end_date && term.start_date <= other.end_date);
    if (earlier >= 0) {
      problems[key("start_date")] = `Overlaps ${year.terms[earlier].name.trim() || `term ${earlier + 1}`}.`;
    }
  });
  return problems;
}

// ── Staff ─────────────────────────────────────────────────────────────────────

export type StaffRow = { key: number; full_name: string; email: string; role: StaffRole };

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export const isBlankRow = (row: StaffRow) => !row.full_name.trim() && !row.email.trim();

/** Problems by row key and field (`<key>.email`), ignoring wholly blank rows. */
export function staffProblems(rows: StaffRow[]): Record<string, string> {
  const problems: Record<string, string> = {};
  const seen = new Map<string, number>();
  for (const row of rows) {
    if (isBlankRow(row)) continue;
    if (!row.full_name.trim()) problems[`${row.key}.full_name`] = "Name is required.";
    const email = row.email.trim().toLowerCase();
    if (!email) problems[`${row.key}.email`] = "Email is required.";
    else if (!EMAIL.test(email)) problems[`${row.key}.email`] = "Enter an email address, like name@example.org.";
    else if (seen.has(email)) problems[`${row.key}.email`] = "This address is on another row.";
    else seen.set(email, row.key);
  }
  return problems;
}

export function staffBody(rows: StaffRow[]): InviteInput[] {
  return rows
    .filter((row) => !isBlankRow(row))
    .map((row) => ({ full_name: row.full_name.trim(), email: row.email.trim(), role: row.role }));
}
