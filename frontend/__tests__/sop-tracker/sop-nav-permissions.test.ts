/**
 * Who sees what in the SOP sidebar.
 *
 * The bug this pins down: Configuration used to be gated on a separate
 * `sop_configuration` app, so a Document Admin — the SOP administrator —
 * couldn't see the Configuration menu at all unless someone also granted them
 * a second group. Now the whole module is one `sop_tracker` app and
 * Configuration asks for the `configure` VERB, which Document Admin carries
 * directly and the SOP Configuration Admin add-on also grants.
 */

import { SOP_TRACKER_NAV, type NavGroup, type NavLink } from "@/lib/nav-configs";

/** Mirrors AppSidebar's visibility rule for a top-level entry. */
function isVisible(
  entry: NavLink | NavGroup,
  rights: string[],
  { isAdmin = false }: { isAdmin?: boolean } = {},
): boolean {
  if (isAdmin) return true;
  if (entry.appId && rights.length === 0) return false;
  if (entry.requiredPermissions) {
    return entry.requiredPermissions.some((p) => rights.includes(p));
  }
  return true;
}

const entry = (label: string) =>
  SOP_TRACKER_NAV.nav.find((e) => e.label === label) as NavLink | NavGroup;

// The seven groups, straight from backend permissions.py.
const DOCUMENT_USER = ["read", "create", "update", "submit"];
const DOCUMENT_ADMIN = [
  "read",
  "create",
  "update",
  "delete",
  "archive",
  "submit",
  "configure",
  "manage_readings",
];
const DOCUMENT_ARCHIVIST = ["read", "archive"];
// The internal reader also holds `submit`: they can author a revision of an
// SOP they can see, and everything behind that verb is owner-scoped to their
// own draft. The external reader only reads (2026-11-24). Neither holds a
// broad `read`, which is what keeps the row rule and the nav narrow.
const READER_EXTERNAL = ["read_external"];
const READER_INTERNAL = ["read_internal_only", "submit"];
// Add-ons as they are actually GRANTED — on their own, which is how the
// Reading Admin bug was found. Each carries what its duty needs to work.
const READING_ADMIN_SOLO = ["read", "manage_readings"];
const CONFIG_ADMIN_SOLO = ["configure"];
const SOP_APPROVER_SOLO = ["read", "approve"];
// ...and stacked on a base group, which must also work.
const READING_ADMIN_ADDON = [...DOCUMENT_USER, "manage_readings"];
const CONFIG_ADMIN_ADDON = [...DOCUMENT_USER, "configure"];

describe("SOP_TRACKER_NAV", () => {
  it("gates every entry on the single collapsed app", () => {
    for (const e of SOP_TRACKER_NAV.nav) {
      expect(e.appId).toBe("sop_tracker");
    }
    expect(SOP_TRACKER_NAV.cta?.appId).toBe("sop_tracker");
  });
});

describe("Configuration tab", () => {
  it("is visible to a SOP administrator with no add-on group", () => {
    expect(isVisible(entry("Configuration"), DOCUMENT_ADMIN)).toBe(true);
  });

  it("is visible to a Document User holding the Configuration Admin add-on", () => {
    expect(isVisible(entry("Configuration"), CONFIG_ADMIN_ADDON)).toBe(true);
  });

  it("is visible to a standalone SOP Configuration Admin", () => {
    // Granted on its own, with no base group — how an administrator actually
    // hands out a single duty.
    expect(isVisible(entry("Configuration"), CONFIG_ADMIN_SOLO)).toBe(true);
  });

  it("is visible to a platform admin", () => {
    // is_admin bypasses permission checks on the server, so the nav must agree
    // or an admin sees less of the module than a group-based admin of it.
    expect(isVisible(entry("Configuration"), [], { isAdmin: true })).toBe(true);
  });

  it("is hidden from a plain Document User", () => {
    expect(isVisible(entry("Configuration"), DOCUMENT_USER)).toBe(false);
  });

  it("is hidden from the scoped readers", () => {
    expect(isVisible(entry("Configuration"), READER_EXTERNAL)).toBe(false);
    expect(isVisible(entry("Configuration"), READER_INTERNAL)).toBe(false);
  });
});

describe("Reading Groups tab", () => {
  it("needs manage_readings — admin tier or the Reading Admin add-on", () => {
    expect(isVisible(entry("Reading Groups"), DOCUMENT_ADMIN)).toBe(true);
    expect(isVisible(entry("Reading Groups"), READING_ADMIN_ADDON)).toBe(true);
  });

  it("is visible to a Reading Admin granted on its own", () => {
    // The reported bug. It also needs Operating Procedures, because a reading
    // group is a set of documents and that is where the picker reads from.
    expect(isVisible(entry("Reading Groups"), READING_ADMIN_SOLO)).toBe(true);
    expect(isVisible(entry("Operating Procedures"), READING_ADMIN_SOLO)).toBe(true);
  });

  it("is hidden from a plain Document User", () => {
    expect(isVisible(entry("Reading Groups"), DOCUMENT_USER)).toBe(false);
  });
});

describe("everyday entries", () => {
  it("shows each scoped reader only the board that can return rows", () => {
    // The boards filter by is_internal, so the other board is guaranteed empty
    // for a scoped reader. Showing it is a trap: an empty list with no
    // explanation reads as "I cannot see my documents".
    expect(isVisible(entry("Operating Procedures"), READER_EXTERNAL)).toBe(true);
    expect(isVisible(entry("Business Procedures"), READER_EXTERNAL)).toBe(false);

    expect(isVisible(entry("Business Procedures"), READER_INTERNAL)).toBe(true);
    expect(isVisible(entry("Operating Procedures"), READER_INTERNAL)).toBe(false);
  });

  it("gives a broad reader both boards", () => {
    for (const board of ["Operating Procedures", "Business Procedures"]) {
      expect(isVisible(entry(board), DOCUMENT_USER)).toBe(true);
      expect(isVisible(entry(board), DOCUMENT_ADMIN)).toBe(true);
    }
  });

  it("leaves My Readings open to both scoped readers", () => {
    // Acknowledging an SOP must not depend on a read verb — that is how an
    // invited reviewer signs.
    for (const rights of [READER_EXTERNAL, READER_INTERNAL]) {
      expect(isVisible(entry("My Readings"), rights)).toBe(true);
    }
  });

  it("keeps Reports away from the scoped readers, who have no broad read", () => {
    expect(isVisible(entry("Reports"), READER_EXTERNAL)).toBe(false);
    expect(isVisible(entry("Reports"), READER_INTERNAL)).toBe(false);
    expect(isVisible(entry("Reports"), DOCUMENT_USER)).toBe(true);
  });

  it("shows an Archivist the boards but not the administration surfaces", () => {
    expect(isVisible(entry("Operating Procedures"), DOCUMENT_ARCHIVIST)).toBe(true);
    expect(isVisible(entry("Reading Groups"), DOCUMENT_ARCHIVIST)).toBe(false);
    expect(isVisible(entry("Configuration"), DOCUMENT_ARCHIVIST)).toBe(false);
  });
});


describe("SOP Approver add-on", () => {
  it("reaches the documents it has to sign off, and no admin surfaces", () => {
    // Approving means opening the document first, so it holds `read`. It is
    // not an administrator: no Configuration, no Reading Groups.
    expect(isVisible(entry("Operating Procedures"), SOP_APPROVER_SOLO)).toBe(true);
    expect(isVisible(entry("Reports"), SOP_APPROVER_SOLO)).toBe(true);
    expect(isVisible(entry("Configuration"), SOP_APPROVER_SOLO)).toBe(false);
    expect(isVisible(entry("Reading Groups"), SOP_APPROVER_SOLO)).toBe(false);
  });
});

describe("no role lands on an empty module", () => {
  it("every group can see at least one nav entry", () => {
    // The Reading Admin report was really this: hold a SOP group, open the
    // module, get Access Denied. Nothing should be able to reach that state.
    const ROLES: Record<string, string[]> = {
      "Document User": DOCUMENT_USER,
      "Document Admin": DOCUMENT_ADMIN,
      "Document Archivist": DOCUMENT_ARCHIVIST,
      "Document Reader Internal": READER_INTERNAL,
      "Document Reader External": READER_EXTERNAL,
      "Reading Admin": READING_ADMIN_SOLO,
      "SOP Configuration Admin": CONFIG_ADMIN_SOLO,
      "SOP Approver": SOP_APPROVER_SOLO,
    };
    const stranded = Object.entries(ROLES)
      .filter(([, rights]) => !SOP_TRACKER_NAV.nav.some((e) => isVisible(e, rights)))
      .map(([role]) => role);
    expect(stranded).toEqual([]);
  });
});
