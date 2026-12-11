/**
 * Attendance's small rules: how a rate reads, and that the app's launcher id,
 * route and sidebar all use the backend module name.
 */

import { ALL_APPS } from "@/lib/apps-registry";
import { countStatuses, formatRate, takeHref } from "@/lib/attendance";
import { NAV_CONFIGS } from "@/lib/nav-configs";

it("shows a rate to one decimal place, and a dash when nobody was marked", () => {
  expect(formatRate(92.5)).toBe("92.5%");
  expect(formatRate(100)).toBe("100.0%");
  expect(formatRate(0)).toBe("0.0%");
  expect(formatRate(null)).toBe("—");
  expect(formatRate(undefined)).toBe("—");
});

it("counts the marks on a register", () => {
  expect(countStatuses(["present", "late", "present", "absent"])).toEqual({
    present: 2,
    absent: 1,
    late: 1,
    excused: 0,
    total: 4,
  });
  expect(countStatuses([])).toEqual({ present: 0, absent: 0, late: 0, excused: 0, total: 0 });
});

it("links to a class's register for a day", () => {
  expect(takeHref("c-1", "2026-01-14")).toBe("/attendance/take?class_id=c-1&date=2026-01-14");
});

it("uses the module name for the launcher id, the route and the sidebar", () => {
  const app = ALL_APPS.find((a) => a.id === "attendance");
  expect(app?.href.split("/")[1]).toBe("attendance");
  expect(app?.category).toBe("education");
  expect(NAV_CONFIGS.attendance.appId).toBe("attendance");
});
