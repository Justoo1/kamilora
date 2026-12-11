import {
  SETTINGS_NAV,
  NAV_CONFIGS,
  HR_NAV,
  INVENTORY_NAV,
  type NavGroup,
  type NavLeaf,
  type NavLink,
  type NavGroupChild,
} from "@/lib/nav-configs";

// The nav is a tree now, so assertions walk it rather than assuming one level.
const isNavGroup = (e: NavGroupChild): e is NavGroup => e.type === "group";

const allLeaves = (children: NavGroupChild[]): NavLeaf[] =>
  children.flatMap((c) => (isNavGroup(c) ? allLeaves(c.children) : [c]));

/** Every href-bearing entry in a whole sidebar config, links included. */
const navLeaves = (nav: typeof INVENTORY_NAV.nav): Array<NavLeaf | NavLink> =>
  nav.flatMap((e): Array<NavLeaf | NavLink> =>
    e.type === "group" ? allLeaves(e.children) : [e],
  );

describe("SETTINGS_NAV", () => {
  it("has the correct appId, appName and appSubtitle", () => {
    expect(SETTINGS_NAV.appId).toBe("settings");
    expect(SETTINGS_NAV.appName).toBe("Settings");
    expect(SETTINGS_NAV.appSubtitle).toBe("Platform Configuration");
  });

  it("has no CTA button", () => {
    expect(SETTINGS_NAV.cta).toBeUndefined();
  });

  it("opens 'Users & Access' group by default", () => {
    expect(SETTINGS_NAV.defaultOpen).toContain("Users & Access");
  });

  describe("nav entries", () => {
    const entryLabels = SETTINGS_NAV.nav.map((e) => e.label);

    it("contains General, Company and Groups top-level links", () => {
      expect(entryLabels).toContain("General");
      expect(entryLabels).toContain("Company");
      expect(entryLabels).toContain("Groups");
    });

    it("contains Users & Access and Technical groups", () => {
      expect(entryLabels).toContain("Users & Access");
      expect(entryLabels).toContain("Technical");
    });

    it("General is a link pointing to /settings/general", () => {
      const entry = SETTINGS_NAV.nav.find(
        (e) => e.label === "General"
      ) as NavLink;
      expect(entry.type).toBe("link");
      expect(entry.href).toBe("/settings/general");
    });

    it("Company is a link pointing to /settings/company", () => {
      const entry = SETTINGS_NAV.nav.find(
        (e) => e.label === "Company"
      ) as NavLink;
      expect(entry.type).toBe("link");
      expect(entry.href).toBe("/settings/company");
    });

    it("Groups is a link pointing to /settings/groups", () => {
      const entry = SETTINGS_NAV.nav.find(
        (e) => e.label === "Groups"
      ) as NavLink;
      expect(entry.type).toBe("link");
      expect(entry.href).toBe("/settings/groups");
    });

    it("Users & Access is a group with correct children", () => {
      const entry = SETTINGS_NAV.nav.find(
        (e) => e.label === "Users & Access"
      ) as NavGroup;
      expect(entry.type).toBe("group");
      const hrefs = allLeaves(entry.children).map((c) => c.href);
      expect(hrefs).toContain("/settings/users");
      expect(hrefs).toContain("/settings/users/access-rights");
    });

    it("Technical is a group with email, api-keys, and scheduled-jobs children", () => {
      const entry = SETTINGS_NAV.nav.find(
        (e) => e.label === "Technical"
      ) as NavGroup;
      expect(entry.type).toBe("group");
      const hrefs = allLeaves(entry.children).map((c) => c.href);
      expect(hrefs).toContain("/settings/technical/email");
      expect(hrefs).toContain("/settings/technical/api-keys");
      expect(hrefs).toContain("/settings/technical/scheduled-jobs");
      expect(hrefs).toContain("/settings/technical/session-management");
    });

    it("every link entry has a non-empty href", () => {
      for (const entry of SETTINGS_NAV.nav) {
        if (entry.type === "link") {
          expect(entry.href).toBeTruthy();
        }
      }
    });

    it("every group child has a non-empty href", () => {
      for (const entry of SETTINGS_NAV.nav) {
        if (entry.type === "group") {
          for (const child of allLeaves(entry.children)) {
            expect(child.href).toBeTruthy();
          }
        }
      }
    });
  });
});

// ── Inventory nav restructure: five top-level tabs, Odoo-aligned ─────────────

describe("INVENTORY_NAV structure", () => {
  const top = (label: string) =>
    INVENTORY_NAV.nav.find((e) => e.label === label) as NavGroup;

  it("has the five Odoo-aligned tabs in order, then the guide", () => {
    /* User Guide is last and outside Configuration on purpose: the operator it
       is written for is the one who cannot open Configuration at all. It is not
       one of the five — it is a help surface hanging off the end, the same
       shape the Procedures uses. */
    expect(INVENTORY_NAV.nav.map((e) => e.label)).toEqual([
      "Overview",
      "Products",
      "Operations",
      "Reporting",
      "Configuration",
      "User Guide",
    ]);
  });

  it("gates the User Guide by app, not by permission", () => {
    /* Reading it is open to anyone holding any inventory group. Replacing the
       PDF is gated on `configure` by the page and again by the endpoint, which
       is where that check belongs — a nav-level gate here would hide the guide
       from exactly the people who need it. */
    const guide = INVENTORY_NAV.nav.find(
      (e) => e.label === "User Guide",
    ) as NavLink;

    expect(guide.type).toBe("link");
    expect(guide.href).toBe("/inventory/user-guide");
    expect(guide.appId).toBe("inventory");
    expect(guide.requiredPermissions).toBeUndefined();
  });

  it("keeps Overview as a link on the dashboard route", () => {
    const overview = INVENTORY_NAV.nav[0] as NavLink;
    expect(overview.type).toBe("link");
    expect(overview.href).toBe("/inventory");
    expect(overview.appId).toBe("inventory");
    expect(overview.requiredPermissions).toEqual(["read"]);
  });

  it("no longer has the old flat entries", () => {
    const labels = INVENTORY_NAV.nav.map((e) => e.label);
    for (const gone of [
      "Dashboard",
      "Receipts",
      "Deliveries",
      "Physical Inventory",
      "Stock Valuation",
      "Inventory Settings",
      "Warehouse Configuration",
      "Product Configuration",
      "Unit of Measurement",
    ]) {
      expect(labels).not.toContain(gone);
    }
  });

  // The regression that matters: a restructure must not lose a screen.
  it("keeps every pre-existing route reachable", () => {
    const hrefs = navLeaves(INVENTORY_NAV.nav).map((c) => c.href);
    for (const href of [
      "/inventory",
      "/inventory?tab=products",
      "/inventory/receipts",
      "/inventory/deliveries",
      "/inventory/physical-inventory",
      // Valuation, Reconciliation and Product Moves are no longer sidebar
      // leaves — they are cards on this hub (NAP-214). Their routes are
      // unchanged and still reachable; the sidebar entry that must exist is
      // the door. `inventory-reports.test.tsx` pins that all three are on it,
      // which is where "a restructure must not lose a screen" is now kept.
      "/inventory/reports",
      // Inventory Settings is gone (NAP-216) — the UoM toggle was all it had
      // and it now lives on the screen it governs.
      "/inventory/config/uom",
      "/inventory/config/warehouses",
      "/inventory/config/locations",
      "/inventory/config/operation-types",
      // /inventory/config/valuation is deliberately absent — the Valuation
      // Accounts leaf is behind SHOW_VALUATION_ACCOUNTS. The page still
      // exists; nothing in the sidebar points at it.
      "/products/config/categories",
      // /products/config/uom and /uom-categories are no longer sidebar leaves
      // — they are cards on /inventory/config/uom (NAP-216). Their routes are
      // unchanged and still reachable; uom-config.test.tsx pins that both
      // cards are on the hub, which is where "a restructure must not lose a
      // screen" is kept for them.
    ]) {
      expect(hrefs).toContain(href);
    }
  });

  it("keeps Configuration flat", () => {
    /* It used to wrap a "Warehouse Management" group. Once Inventory Settings
       moved out (NAP-216) that group held nothing but one list, so it was a
       level that existed only to be opened before the real list appeared —
       removed in NAP-217. Its four leaves sit directly under Configuration.

       Putting the nested group back makes this fail. */
    const config = top("Configuration");
    expect(config.children.filter(isNavGroup)).toHaveLength(0);
    expect(allLeaves(config.children).map((c) => c.href)).toEqual([
      "/inventory/config/warehouses",
      "/inventory/config/locations",
      "/inventory/config/operation-types",
      "/inventory/config/uom",
    ]);
  });

  // Configuration is single-app now that product config and UoM moved under
  // Products, so it can carry one group-level gate.
  it("gates Configuration on inventory:configure and holds no products screens", () => {
    const config = top("Configuration");
    expect(config.appId).toBe("inventory");
    expect(config.requiredPermissions).toEqual(["configure"]);
    for (const leaf of allLeaves(config.children)) {
      expect(leaf.appId).toBeUndefined(); // inherits inventory
      expect(leaf.href.startsWith("/inventory/")).toBe(true);
    }
  });

  // The D-11/D-12 trap: a group spanning both apps must not carry either app's
  // gate, or it hides one app's screens from someone entitled to them.
  it("leaves the mixed Products group ungated and gates its leaves individually", () => {
    const products = top("Products");
    expect(products.appId).toBeUndefined();
    expect(products.requiredPermissions).toBeUndefined();
    for (const leaf of allLeaves(products.children)) {
      expect(leaf.appId).toBeDefined();
    }
  });

  // The whole reason product config moved out of Configuration: a product
  // manager with no inventory rights must still reach their own screens.
  it("puts every product screen on the products app", () => {
    const byLabel = Object.fromEntries(
      allLeaves(top("Products").children).map((c) => [c.label, c]),
    );
    for (const label of ["Products", "Product Categories"]) {
      expect(byLabel[label].appId).toBe("products");
    }
    /* Unit Categories and Units of Measure left this group (NAP-216) — they
       are cards on Configuration → Warehouse Management → UoM, beside the
       switch that decides whether either of them does anything. */
    expect(byLabel["Unit Categories"]).toBeUndefined();
    expect(byLabel["Units of Measure"]).toBeUndefined();
    // Valuation Accounts was the one `inventory` leaf in this group and is now
    // hidden (SHOW_VALUATION_ACCOUNTS), which makes the group uniformly
    // `products`. Worth asserting: the "MIXED" comment on it is the reason it
    // carries no group-level gate, and that reasoning has to survive the
    // absence — putting a gate back on now would be the tempting mistake.
    expect(byLabel["Valuation Accounts"]).toBeUndefined();
    expect(top("Products").requiredPermissions).toBeUndefined();
  });

  it("gates Operations and Reporting on inventory:read, never configure", () => {
    /* Operations is a group, Reporting is a single link since NAP-214 — but
       the gate is the same on both. NAP-136 invariant: every /inventory GET
       needs only `read`, so neither may ever inherit `configure`. */
    for (const label of ["Operations", "Reporting"]) {
      const entry = top(label);
      expect(entry.appId).toBe("inventory");
      expect(entry.requiredPermissions).toEqual(["read"]);
    }
  });

  it("opens Reporting as one door, not three leaves", () => {
    /* Found on the raw nav rather than through `top`, which casts to NavGroup —
       the point of this test is that Reporting is no longer a group. */
    const reporting = INVENTORY_NAV.nav.find((e) => e.label === "Reporting");
    expect(reporting?.type).toBe("link");
    expect(reporting && "href" in reporting ? reporting.href : undefined).toBe(
      "/inventory/reports",
    );
    // The three it replaced must not also still be in the sidebar — two ways
    // to the same screen is the duplication this collapsed.
    const hrefs = navLeaves(INVENTORY_NAV.nav).map((c) => c.href);
    for (const gone of [
      "/inventory/valuation",
      "/inventory/reconciliation",
      "/inventory/moves",
    ]) {
      expect(hrefs).not.toContain(gone);
    }
  });

  it("keeps Internal Transfers out of Operations", () => {
    /* Relocating between our own shelves is what Physical Inventory's Relocate
       already does (NAP-214). The board and its routes still exist — only the
       way in is gone, so a transfer raised elsewhere still opens. */
    const ops = allLeaves(top("Operations").children);
    expect(ops.map((c) => c.label)).not.toContain("Internal Transfers");
    expect(ops.map((c) => c.href)).not.toContain("/inventory/internal-transfers");
    // The control: its siblings are still there, so this is not passing
    // against an Operations group that lost everything.
    expect(ops.map((c) => c.label)).toEqual(
      expect.arrayContaining(["Receipts", "Deliveries", "Physical Inventory"]),
    );
  });

  it("calls the on-hand screen Physical Inventory, not Odoo's name for it", () => {
    /* What the screen shows is the count of what is physically on each shelf.
       Adjusting is one thing you can do from it rather than its purpose, and
       the route already said so. */
    const ops = allLeaves(top("Operations").children);
    expect(ops.map((c) => c.label)).toContain("Physical Inventory");
    expect(ops.map((c) => c.label)).not.toContain("Inventory Adjustments");
    expect(
      ops.find((c) => c.label === "Physical Inventory")?.href,
    ).toBe("/inventory/physical-inventory");
  });

  it("keeps Stock Counts out of Operations while it is hidden", () => {
    /* Physical Inventory already corrects a line at a time, and two screens
       that both "fix the number" is the pair nobody can choose between. */
    const ops = allLeaves(top("Operations").children);
    expect(ops.map((c) => c.label)).not.toContain("Stock Counts");
  });

  it("puts Reordering Rules with the operations, not under Configuration", () => {
    // Seeing what has run out is a read anyone with `read` may do; setting a
    // minimum needs `configure`. The nav follows the read (NAP-158).
    const leaf = navLeaves(INVENTORY_NAV.nav).find(
      (c) => c.label === "Reordering Rules",
    );
    expect(leaf?.href).toBe("/inventory/reorder-rules");
    expect(
      allLeaves(top("Configuration").children).map((c) => c.label),
    ).not.toContain("Reordering Rules");
  });

  // ── NAP-155 / NAP-156: feature-flagged leaves ──────────────────────────────

  it("gates Shelves on the inventory storage_locations flag", () => {
    const locations = allLeaves(top("Configuration").children).find(
      (c) => c.label === "Shelves",
    );
    expect(locations?.featureFlag).toBe("storage_locations");
    expect(locations?.featureFlagApp).toBe("inventory");
  });

  it("leaves the UoM hub unflagged, because it is where the flag is set", () => {
    /* The two unit leaves used to carry `uom_enabled`. Their replacement must
       NOT: this is the screen that turns the flag on, so hiding it while off
       would make it unreachable forever — the switch would have nowhere left
       to be flipped from (NAP-216). */
    const uom = allLeaves(top("Configuration").children).find(
      (c) => c.href === "/inventory/config/uom",
    );
    expect(uom).toBeDefined();
    expect(uom?.featureFlag).toBeUndefined();
  });

  it("flags nothing outside that one leaf", () => {
    const flagged = navLeaves(INVENTORY_NAV.nav)
      .filter((c) => "featureFlag" in c && c.featureFlag)
      .map((c) => c.label);
    // Only Shelves now. The two UoM leaves that used to be flagged are cards
    // behind an unflagged hub — see the test above for why it cannot be
    // flagged itself.
    expect(flagged.sort()).toEqual(["Shelves"]);
  });
});

describe("NAV_CONFIGS", () => {
  it("registers settings under the 'settings' key", () => {
    expect(NAV_CONFIGS["settings"]).toBe(SETTINGS_NAV);
  });

  it("preserves all pre-existing module registrations", () => {
    expect(NAV_CONFIGS["hr"]).toBe(HR_NAV);
    expect(NAV_CONFIGS["studies"]).toBeDefined();
    expect(NAV_CONFIGS["veterinary"]).toBeDefined();
    expect(NAV_CONFIGS["compliance"]).toBeDefined();
  });
});
