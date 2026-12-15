/**
 * Apps available from home: which dashboard routes a user outside the office
 * network may see (lib/remote-access.ts, backend auth/remote_access.py).
 */

import { ALL_APPS } from "@/lib/apps-registry";
import { isRouteOpenOffNetwork } from "@/lib/remote-access";

it("opens the pages of the user's home apps", () => {
  expect(isRouteOpenOffNetwork("/calendar", ["calendar"])).toBe(true);
  expect(isRouteOpenOffNetwork("/calendar/events/123", ["calendar"])).toBe(true);
  expect(isRouteOpenOffNetwork("/synapse/channels/abc", ["calendar", "synapse"])).toBe(true);
});

it("closes every other app's pages", () => {
  expect(isRouteOpenOffNetwork("/facility/reservations/1", ["calendar"])).toBe(false);
  expect(isRouteOpenOffNetwork("/synapse", ["calendar"])).toBe(false);
  expect(isRouteOpenOffNetwork("/settings/users", ["calendar", "synapse"])).toBe(false);
  expect(isRouteOpenOffNetwork("/calendar", null)).toBe(false);
});

it("always opens the launcher", () => {
  expect(isRouteOpenOffNetwork("/apps", [])).toBe(true);
  expect(isRouteOpenOffNetwork("/", [])).toBe(true);
});

it("always opens the device's own offline pages", () => {
  expect(isRouteOpenOffNetwork("/offline", [])).toBe(true);
  expect(isRouteOpenOffNetwork("/offline/registers/take", null)).toBe(true);
  expect(isRouteOpenOffNetwork("/offlinex", [])).toBe(false);
});

it("finds each home app under /<backend module name>", () => {
  // remote_apps holds backend module names (REMOTE_APPS in
  // auth/remote_access.py); the route rule and the launcher both assume the
  // app's id and first route segment are the same name. An app added there
  // whose route differs (study-radar vs study_radar) needs a mapping first.
  for (const key of ["calendar", "synapse"]) {
    const app = ALL_APPS.find((a) => a.id === key);
    expect(app?.href.split("/")[1]).toBe(key);
  }
});
