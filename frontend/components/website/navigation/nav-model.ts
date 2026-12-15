/**
 * The menu editor's working copy of a menu, and the rules it is checked
 * against before saving. The rules mirror `NavItemIn`/`NavSave` in
 * `backend/app/api/v1/website/schemas.py` and `save_nav` in
 * `services/site.py`: a label, then a page or an address but not both; the
 * header may have one level of sub-items, the footer none.
 */

import type { FieldErrors } from "@/lib/api-errors";
import { WEB_LIMITS, type NavItem, type NavItemIn, type NavLocation, type PageOption } from "@/lib/website";
import { hrefProblem } from "@/lib/website-blocks";

export type TargetKind = "page" | "url";

export interface DraftItem {
  /** Stays with the row while it is edited and moved; never sent. */
  key: string;
  label: string;
  target: TargetKind;
  page_id: string;
  url: string;
  open_in_new_tab: boolean;
  children: DraftItem[];
}

let counter = 0;
export const newKey = () => `item-${++counter}`;

export function newDraft(): DraftItem {
  return { key: newKey(), label: "", target: "page", page_id: "", url: "", open_in_new_tab: false, children: [] };
}

export function toDrafts(items: NavItem[]): DraftItem[] {
  return items.map((item) => ({
    key: newKey(),
    label: item.label,
    target: item.page_id ? "page" : "url",
    page_id: item.page_id ?? "",
    url: item.url ?? "",
    open_in_new_tab: item.open_in_new_tab,
    children: toDrafts(item.children ?? []),
  }));
}

/** What is sent: trimmed, with only the chosen kind of target filled in. */
export function toPayload(items: DraftItem[], location: NavLocation): NavItemIn[] {
  const one = (item: DraftItem, withChildren: boolean): NavItemIn => ({
    label: item.label.trim(),
    page_id: item.target === "page" ? item.page_id || null : null,
    url: item.target === "url" ? item.url.trim() || null : null,
    open_in_new_tab: item.open_in_new_tab,
    children: withChildren ? item.children.map((child) => one(child, false)) : [],
  });
  return items.map((item) => one(item, location === "header"));
}

/** "Item 2" or "Item 2, sub-item 1": how a problem names its row. */
export function rowName(index: number, childIndex?: number): string {
  return childIndex === undefined ? `Item ${index + 1}` : `Item ${index + 1}, sub-item ${childIndex + 1}`;
}

export interface Problem {
  /** `<row key>.label` or `<row key>.target`; "menu" for the menu as a whole. */
  field: string;
  where: string;
  message: string;
}

/** Every problem in the menu, in the order the rows are shown. `pages` is
 *  left out until the list of pages has loaded. */
export function validateMenu(items: DraftItem[], location: NavLocation, pages?: PageOption[]): Problem[] {
  const problems: Problem[] = [];
  const known = pages ? new Set(pages.map((p) => p.id)) : null;

  const check = (item: DraftItem, where: string) => {
    const label = item.label.trim();
    if (!label) problems.push({ field: `${item.key}.label`, where, message: "Label is required." });
    else if (label.length > WEB_LIMITS.navLabel) {
      problems.push({ field: `${item.key}.label`, where, message: `Label must be ${WEB_LIMITS.navLabel} characters or fewer.` });
    }
    if (item.target === "page") {
      if (!item.page_id) {
        problems.push({ field: `${item.key}.target`, where, message: "Choose a page or type an address." });
      } else if (known && !known.has(item.page_id)) {
        problems.push({ field: `${item.key}.target`, where, message: "This page no longer exists. Choose another." });
      }
    } else {
      const url = item.url.trim();
      const bad = hrefProblem(url, "Address");
      if (!url) problems.push({ field: `${item.key}.target`, where, message: "Choose a page or type an address." });
      else if (bad) problems.push({ field: `${item.key}.target`, where, message: bad });
      else if (url.length > WEB_LIMITS.url) {
        problems.push({ field: `${item.key}.target`, where, message: `Address must be ${WEB_LIMITS.url} characters or fewer.` });
      }
    }
  };

  if (items.length > WEB_LIMITS.navItems) {
    problems.push({ field: "menu", where: "Menu", message: `A menu can have up to ${WEB_LIMITS.navItems} items.` });
  }
  items.forEach((item, index) => {
    check(item, rowName(index));
    if (location !== "header") return;
    if (item.children.length > WEB_LIMITS.navChildren) {
      problems.push({
        field: `${item.key}.children`,
        where: rowName(index),
        message: `An item can have up to ${WEB_LIMITS.navChildren} sub-items.`,
      });
    }
    item.children.forEach((child, childIndex) => check(child, rowName(index, childIndex)));
  });
  return problems;
}

export function problemsByField(problems: Problem[]): FieldErrors {
  const out: FieldErrors = {};
  for (const problem of problems) if (!(problem.field in out)) out[problem.field] = problem.message;
  return out;
}

/**
 * The API's field errors (`items.1.label`, `items.0.children.2.url`) put on
 * the rows they are about. What names no row (`items`) comes back in `rest`
 * for the banner.
 */
export function placeServerErrors(fields: FieldErrors, items: DraftItem[]): { byField: FieldErrors; rest: string[] } {
  const byField: FieldErrors = {};
  const rest: string[] = [];
  for (const [path, message] of Object.entries(fields)) {
    const match = /^items\.(\d+)(?:\.children\.(\d+))?\.(\w+)$/.exec(path);
    const top = match ? items[Number(match[1])] : undefined;
    const row = match && match[2] !== undefined ? top?.children[Number(match[2])] : top;
    if (!match || !row) {
      rest.push(message);
      continue;
    }
    const field = match[3] === "label" ? "label" : match[3] === "children" ? "children" : "target";
    const key = `${row.key}.${field}`;
    if (!(key in byField)) byField[key] = message;
  }
  return { byField, rest };
}

/** Moves the item at `from` to `to`; the same list back when either is out of range. */
export function moveItem<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
  const next = [...list];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}
