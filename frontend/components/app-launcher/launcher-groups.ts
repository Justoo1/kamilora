import type { AppModule } from "@/lib/apps-registry";

// Launcher-only grouping for the category tabs and grouped sections. Kept apart
// from the registry's `category` (which the legacy launcher still reads) so the
// launcher's sections can change without touching the registry.

export type LauncherGroupId = "research" | "quality" | "business" | "workspace";

export type LauncherGroup = {
  id: LauncherGroupId;
  name: string;
  blurb: string;
};

export const LAUNCHER_GROUPS: LauncherGroup[] = [
  { id: "research", name: "Research & Labs", blurb: "Projects, Test Systems and Test Facility" },
  { id: "quality", name: "Quality & Compliance", blurb: "Keep everything audit-ready" },
  { id: "business", name: "Business & Operations", blurb: "Accounting, Clients, Vendors, Supplies" },
  { id: "workspace", name: "Workspace", blurb: "Everyday tools" },
];

// Research & Labs, Quality & Compliance and Business & Operations hold only
// the apps listed here; every other app — including one added to the
// registry later — sits in Workspace.
const APP_GROUP: Record<string, LauncherGroupId> = {
  "study-radar": "research",
  "test-management": "research",
  facility: "research",

  compliance: "quality",
  deviation_tracker: "quality",
  documents: "quality",
  document_library: "quality",

  accounting: "business",
  partners: "business",
  sales: "business",
  purchase: "business",
  supply_ordering: "business",
};

export function groupOf(app: AppModule): LauncherGroupId {
  return APP_GROUP[app.id] ?? "workspace";
}

// Placeholder cards the launcher doesn't show: Incidents is covered by
// Deviation Tracker.
const HIDDEN_APPS = new Set(["incidents"]);

// Card names that differ from the registry's (the app and its pages keep theirs).
const LAUNCHER_NAMES: Record<string, string> = {
  documents: "Word Templates",
};

/** The launcher's view of the apps a user can open: hidden cards out, launcher names in. */
export function launcherApps(apps: AppModule[]): AppModule[] {
  return apps
    .filter((app) => !HIDDEN_APPS.has(app.id))
    .map((app) => (LAUNCHER_NAMES[app.id] ? { ...app, name: LAUNCHER_NAMES[app.id] } : app));
}
