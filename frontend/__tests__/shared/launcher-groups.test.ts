/**
 * App launcher sections: which group each card sits in, and the launcher's
 * own card list (placeholders hidden, launcher-only names).
 */

import { groupOf, launcherApps } from "@/components/app-launcher/launcher-groups";
import { ALL_APPS } from "@/lib/apps-registry";

const shown = launcherApps(ALL_APPS);
const namesIn = (group: string) =>
  shown.filter((a) => groupOf(a) === group).map((a) => a.name).sort();

it("puts Projects, Test System Management and Facility in Research & Labs", () => {
  expect(namesIn("research")).toEqual(["Facility", "Projects", "Test System Management"]);
});

it("puts Compliance, Deviation Tracker, Document Library and Word Templates in Quality & Compliance", () => {
  expect(namesIn("quality")).toEqual([
    "Compliance",
    "Deviation Tracker",
    "Document Library",
    "Word Templates",
  ]);
});

it("puts Accounting, Partners, Sales, Purchase and Supply Ordering in Business & Operations", () => {
  expect(namesIn("business")).toEqual(["Accounting", "Partners", "Purchase", "Sales", "Supply Ordering"]);
});

it("puts every other app in Workspace", () => {
  expect(namesIn("workspace")).toEqual(
    expect.arrayContaining([
      "QADM", "Procedures", "Chemical Inventory", "Environmental", "Pharmacy",
      "Veterinary Care", "Inventory", "Consultants", "Cost Estimate", "Maintenance", "CRM",
    ]),
  );
  expect(groupOf({ ...ALL_APPS[0], id: "some-new-app" })).toBe("workspace");
});

it("hides the Incidents placeholder", () => {
  expect(shown.some((a) => a.id === "incidents")).toBe(false);
});

it("renames only the launcher card for Documents, not the registry entry", () => {
  expect(shown.find((a) => a.id === "documents")?.name).toBe("Word Templates");
  expect(ALL_APPS.find((a) => a.id === "documents")?.name).toBe("Documents");
});
