/**
 * Projects and Pharmacy route under hyphenated slugs ("study-radar",
 * "substance-tracker"), but their groups are stored under the backend names
 * ("study_radar", "substance_tracker"). Matching on the slug hid both launcher
 * cards from every non-admin, and the sidebar's New Study, Register a Substance
 * and Pharmacy Configuration with them (found 2026-10-11).
 */
import { getAppsForUser } from "@/lib/apps-registry";
import { NAV_CONFIGS } from "@/lib/nav-configs";
import { resolvePermissions } from "@/lib/use-app-permissions";

describe("research apps match groups by their backend names", () => {
  it("shows the Projects card to a Projects user", () => {
    const ids = getAppsForUser(false, new Set(["study_radar"])).map((app) => app.id);
    expect(ids).toContain("study-radar");
  });

  it("shows the Pharmacy card to a Pharmacy user", () => {
    const ids = getAppsForUser(false, new Set(["substance_tracker"])).map((app) => app.id);
    expect(ids).toContain("substance-tracker");
  });

  it("checks the sidebars' permissions under the backend names", () => {
    const groups = [
      { app_name: "study_radar", permissions: ["read", "create"] },
      { app_name: "substance_tracker", permissions: ["read", "create", "configure"] },
    ];
    const studyRadar = NAV_CONFIGS["study-radar"];
    const pharmacy = NAV_CONFIGS["substance-tracker"];
    expect(resolvePermissions(groups, studyRadar.cta?.appId ?? studyRadar.appId).has("create")).toBe(true);
    expect(resolvePermissions(groups, pharmacy.cta?.appId ?? pharmacy.appId).has("create")).toBe(true);
    expect(resolvePermissions(groups, pharmacy.appId).has("configure")).toBe(true);
  });
});
