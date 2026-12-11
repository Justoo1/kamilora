import { render, screen, waitFor, fireEvent } from "@/test-utils";
import { AppSidebar } from "@/components/shared/AppSidebar";
import { usePathname } from "next/navigation";

/**
 * The Inventory sidebar's five-tab structure, and the two feature flags that
 * hide leaves inside it (NAP-155 storage locations, NAP-156 UoM).
 *
 * The thing worth testing here is not that a flag hides a leaf — it is that
 * hiding by flag and hiding by permission stay independent, across two backend
 * apps. A user entitled to one app's screens must never lose them because of the
 * other app's rights or the other app's flags.
 *
 * Product config now lives under the top-level `Products` tab rather than under
 * `Configuration`, precisely so a product manager with no `inventory: configure`
 * keeps their own screens. That case is asserted below and is the reason the
 * restructure happened.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, getInventorySettings: jest.fn() };
});

jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return { ...actual, getProductSettings: jest.fn() };
});

import { getInventorySettings } from "@/lib/inventory";
import { getProductSettings } from "@/lib/products";

const INVENTORY_CONFIGURE = {
  app_name: "inventory",
  permissions: ["read", "create", "update", "configure"],
};
const PRODUCTS_WRITE = {
  app_name: "products",
  permissions: ["read", "create", "update"],
};

/* The three inventory tiers, copied from `backend/app/api/v1/inventory/
   permissions.py` — the real grants, not a convenient approximation.
   `INVENTORY_CONFIGURE` above is a synthetic set used to exercise the flag and
   cross-app rules; these exist so the tabs each tier actually sees are pinned
   against what the database really hands out. */
const INVENTORY_ADMIN = {
  app_name: "inventory",
  permissions: ["read", "create", "update", "delete", "configure"],
};
const INVENTORY_MANAGER = {
  app_name: "inventory",
  permissions: ["read", "create", "update", "configure"],
};
const INVENTORY_USER = {
  app_name: "inventory",
  permissions: ["read", "create", "update"],
};

const withGroups = (groups: { app_name: string; permissions: string[] }[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const flags = ({ storage = true, uom = true } = {}) => {
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: storage,
  });
  (getProductSettings as jest.Mock).mockResolvedValue({
    id: "p1",
    uom_enabled: uom,
  });
};

/**
 * Groups render collapsed (the pathname here matches none of them), so a leaf
 * is not in the DOM until its group is expanded — and with nesting, until every
 * ancestor is expanded too. Pass the whole path: openGroup("Configuration",
 * "Warehouse Management").
 *
 * Groups render as <button>, leaves as <a>. Querying by role rather than text
 * matters here: the `Products` group contains a `Products` leaf (as Odoo's does),
 * so a bare findByText would match both.
 */
async function openGroup(...labels: string[]) {
  for (const label of labels) {
    fireEvent.click(await screen.findByRole("button", { name: label }));
  }
}

const leaf = (name: string) => screen.queryByRole("link", { name });
const findLeaf = (name: string) => screen.findByRole("link", { name });
const group = (name: string) => screen.queryByRole("button", { name });

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_CONFIGURE, PRODUCTS_WRITE]));
  flags();
});

// ── The five tabs ─────────────────────────────────────────────────────────────

it("shows all five top-level tabs to someone entitled to both apps", async () => {
  render(<AppSidebar appId="inventory" />);

  expect(await screen.findByRole("link", { name: "Overview" })).toBeInTheDocument();
  for (const label of ["Products", "Operations", "Configuration"]) {
    expect(group(label)).toBeInTheDocument();
  }
  /* Reporting is a LINK, not an expandable group, since NAP-214 — its three
     leaves became cards on /inventory/reports. Still one of the five tabs,
     still reached in one click, just not something that opens. */
  expect(
    await screen.findByRole("link", { name: "Reporting" }),
  ).toBeInTheDocument();
});

it("opens Configuration straight onto its leaves", async () => {
  /* It used to hold a "Warehouse Management" group, so reaching Warehouses
     took two clicks. Once Inventory Settings moved out (NAP-216) that group
     wrapped one list and nothing else, so it went (NAP-217).

     Putting the nested group back makes this fail on the second assertion —
     Warehouses would need another click. */
  render(<AppSidebar appId="inventory" />);

  expect(group("Warehouse Management")).not.toBeInTheDocument();
  await openGroup("Configuration");

  expect(await findLeaf("Warehouses")).toBeInTheDocument();
  // Still no intermediate group to open.
  expect(group("Warehouse Management")).not.toBeInTheDocument();
});

it("gives an inventory-only user the whole Products group", async () => {
  // The D-11/D-12 trap, now closed from the other side: an `inventory` grant
  // carries the equivalent products right, so this user gets the products
  // leaves as well as the inventory one rather than a half-empty group.
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_CONFIGURE]));

  render(<AppSidebar appId="inventory" />);

  await openGroup("Products");
  expect(leaf("Product Categories")).toBeInTheDocument();
  /* Units of Measure left this group (NAP-216) — it is a card on the UoM hub
     under Warehouse Management now. The claim still holds, just through a
     different leaf: an inventory grant carries the equivalent products right,
     so the products-owned Product Categories is visible here. */
  expect(leaf("Units of Measure")).not.toBeInTheDocument();
});

it("keeps the mixed Products group for a products-only user, minus the inventory leaf", async () => {
  // The mirror, which is the direction the old layout got wrong — and the
  // direction the merge deliberately does NOT run: products implies nothing
  // about inventory, so Configuration stays shut.
  //
  // Valuation Accounts used to be the inventory leaf asserted absent here. It
  // is hidden from everybody now (SHOW_VALUATION_ACCOUNTS), so its absence no
  // longer proves anything about permissions — Configuration carries the
  // point on its own.
  mockUseAuth.mockReturnValue(withGroups([PRODUCTS_WRITE]));

  render(<AppSidebar appId="inventory" />);

  await openGroup("Products");
  expect(leaf("Product Categories")).toBeInTheDocument();
  expect(group("Configuration")).not.toBeInTheDocument();
});

// The whole reason product config moved out of Configuration.
it("gives a products-only user their config screens despite no inventory rights", async () => {
  mockUseAuth.mockReturnValue(withGroups([PRODUCTS_WRITE]));

  render(<AppSidebar appId="inventory" />);

  await openGroup("Products");
  /* Unit Categories and Units of Measure left this group (NAP-216). Product
     Categories is the products-owned leaf that carries the claim now: a user
     with no inventory rights still reaches their own config screens. */
  expect(leaf("Product Categories")).toBeInTheDocument();
});

it("hides the configure-gated Configuration from an operator", async () => {
  mockUseAuth.mockReturnValue(
    withGroups([{ app_name: "inventory", permissions: ["read", "create", "update"] }]),
  );

  render(<AppSidebar appId="inventory" />);

  // They keep the operational screens…
  expect(group("Operations")).toBeInTheDocument();
  await openGroup("Operations");
  expect(await findLeaf("Receipts")).toBeInTheDocument();
  // …and none of the configuration.
  expect(group("Configuration")).not.toBeInTheDocument();

  // Products stays, because their inventory write rights now answer for the
  // products ones.
  expect(group("Products")).toBeInTheDocument();
  await openGroup("Products");
  expect(await findLeaf("Product Categories")).toBeInTheDocument();
});

it("keeps Reporting on read, not configure", async () => {
  mockUseAuth.mockReturnValue(
    withGroups([{ app_name: "inventory", permissions: ["read"] }]),
  );

  render(<AppSidebar appId="inventory" />);

  /* A plain `read` still reaches Reporting. NAP-136's invariant is that every
     /inventory GET needs only `read`, and collapsing three leaves into one
     hub must not have quietly raised the bar (NAP-214). */
  expect(await findLeaf("Reporting")).toBeInTheDocument();

  // The control: Configuration is `configure`, so this reader must NOT see it.
  // Without it, "Reporting is visible" would also hold for a sidebar that had
  // stopped gating anything at all.
  expect(group("Configuration")).not.toBeInTheDocument();
});

// ── NAP-155: storage locations ────────────────────────────────────────────────

it("shows the Shelves leaf while storage locations are on", async () => {
  render(<AppSidebar appId="inventory" />);
  await openGroup("Configuration");
  expect(await findLeaf("Shelves")).toBeInTheDocument();
});

it("hides the Shelves leaf when storage locations are off", async () => {
  flags({ storage: false });

  render(<AppSidebar appId="inventory" />);

  // Its group survives on the strength of its other leaves…
  await openGroup("Configuration");
  expect(await findLeaf("Warehouses")).toBeInTheDocument();
  await waitFor(() => expect(leaf("Shelves")).not.toBeInTheDocument());
});

it("does not let the inventory flag disturb the UoM hub", async () => {
  /* The two flagged UoM leaves became cards on an unflagged hub (NAP-216), so
     what this guards is now the hub's own independence from the storage flag
     — the pair of flags still must not reach across to each other. */
  flags({ storage: false, uom: true });

  render(<AppSidebar appId="inventory" />);

  await openGroup("Configuration");
  expect(await findLeaf("UoM")).toBeInTheDocument();
});

// ── NAP-156: UoM ──────────────────────────────────────────────────────────────

it("keeps the UoM hub reachable when UoM is off", async () => {
  /* The hub must NOT follow the flag, and this is the test that says why:
     it is the screen the switch lives on, so hiding it while off would leave
     the flag with nowhere to be turned back on from (NAP-216).

     Adding `featureFlag: "uom_enabled"` to the UoM leaf makes this fail. */
  flags({ uom: false });

  render(<AppSidebar appId="inventory" />);

  await openGroup("Configuration");
  expect(await findLeaf("UoM")).toBeInTheDocument();

  // Product Categories is unflagged and still there — the control, so this is
  // not passing against a sidebar that stopped hiding anything at all.
  await openGroup("Products");
  expect(await findLeaf("Product Categories")).toBeInTheDocument();
});

it("does not let the UoM flag disturb the Shelves leaf", async () => {
  flags({ uom: false, storage: true });

  render(<AppSidebar appId="inventory" />);
  await openGroup("Configuration");
  expect(await findLeaf("Shelves")).toBeInTheDocument();
});

it("leaves Product Categories alone when UoM is off", async () => {
  // uom_enabled governs the unit screens behind the hub, not everything in
  // the products app.
  flags({ uom: false });

  render(<AppSidebar appId="inventory" />);
  await openGroup("Products");
  expect(await findLeaf("Product Categories")).toBeInTheDocument();
});

// ── Loading and failure ───────────────────────────────────────────────────────

it("shows flagged leaves rather than hiding them when a flag fetch fails", async () => {
  // Erring towards visible: the endpoints behind these leaves keep their own
  // permission gate, so a wrongly-shown leaf is refused server-side, whereas a
  // wrongly-hidden one silently removes a screen the tenant has data in.
  (getInventorySettings as jest.Mock).mockRejectedValue(new Error("boom"));
  (getProductSettings as jest.Mock).mockRejectedValue(new Error("boom"));

  render(<AppSidebar appId="inventory" />);

  await openGroup("Configuration");
  expect(await findLeaf("Shelves")).toBeInTheDocument();
  expect(leaf("UoM")).toBeInTheDocument();
});

it("still fetches inventory settings for a user with no products rights", async () => {
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_CONFIGURE]));

  render(<AppSidebar appId="inventory" />);
  await screen.findByRole("button", { name: "Configuration" });

  // The inventory flag is still needed for the Shelves leaf.
  await waitFor(() => expect(getInventorySettings).toHaveBeenCalled());
});

// ── An administrator is not a lesser user ─────────────────────────────────────

const asAdmin = () => ({
  state: {
    status: "authenticated",
    // No groups at all: `is_admin` is the whole grant, which is the shape the
    // server treats as a bypass.
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

it("shows Configuration to an administrator", async () => {
  /* The regression: this sidebar kept its own idea of what `is_admin` grants —
     read, create, update, delete — and `configure` was added to the app later
     without it. So the Configuration group, gated on `configure`, was hidden
     from the one account that bypasses every check on the server.

     The effect was an administrator seeing *less* than a plain Inventory Admin,
     and Warehouse Management being reachable by typing the URL but not by
     clicking anything. */
  mockUseAuth.mockReturnValue(asAdmin());
  flags();
  render(<AppSidebar appId="inventory" />);

  expect(await screen.findByRole("button", { name: "Configuration" })).toBeInTheDocument();
});

it("lets an administrator reach Warehouse Management", async () => {
  mockUseAuth.mockReturnValue(asAdmin());
  flags();
  render(<AppSidebar appId="inventory" />);

  await openGroup("Configuration");
  expect(await findLeaf("Warehouses")).toBeInTheDocument();
  expect(leaf("Operation Types")).toBeInTheDocument();
});

it("gives an administrator at least what the equivalent group grants", async () => {
  /* The invariant behind both tests above. Whatever an Inventory Admin can see,
     an administrator must see too — anything less means the bypass is a
     downgrade, which is how this bug read from the outside. */
  flags();
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_CONFIGURE]));
  const { unmount } = render(<AppSidebar appId="inventory" />);
  const asGroupMember = (await screen.findAllByRole("button")).map(
    (b) => b.textContent,
  );
  unmount();

  mockUseAuth.mockReturnValue(asAdmin());
  render(<AppSidebar appId="inventory" />);
  const asAdministrator = (await screen.findAllByRole("button")).map(
    (b) => b.textContent,
  );

  for (const entry of asGroupMember) {
    expect(asAdministrator).toContain(entry);
  }
});

// ── Each tier, against the grant the database actually gives it ───────────────

it("shows Configuration to an Inventory Admin", async () => {
  // The tier the operator is most likely to be on, with no other group and no
  // `is_admin` to fall back on.
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_ADMIN]));
  render(<AppSidebar appId="inventory" />);

  expect(
    await screen.findByRole("button", { name: "Configuration" }),
  ).toBeInTheDocument();
});

it("lets an Inventory Admin reach Warehouse Management", async () => {
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_ADMIN]));
  render(<AppSidebar appId="inventory" />);

  await openGroup("Configuration");
  expect(await findLeaf("Warehouses")).toBeInTheDocument();
  expect(leaf("Operation Types")).toBeInTheDocument();
});

it("shows Configuration to an Inventory Manager too", async () => {
  // `configure` is Manager and up — Odoo's read-only-locations-for-Stock-User
  // rule. A Manager reshapes the warehouse; only Admin destroys things.
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_MANAGER]));
  render(<AppSidebar appId="inventory" />);

  expect(
    await screen.findByRole("button", { name: "Configuration" }),
  ).toBeInTheDocument();
});

it("keeps Configuration away from an Inventory User", async () => {
  /* The other half of the rule, and the reason `configure` exists as its own
     right: an operator moves stock all day without being able to reshape the
     warehouse it lives in. If this ever starts passing, the tier split has
     stopped meaning anything. */
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_USER]));
  render(<AppSidebar appId="inventory" />);

  expect(await screen.findByRole("link", { name: "Overview" })).toBeInTheDocument();
  expect(group("Configuration")).not.toBeInTheDocument();
});

// ── User Guide ───────────────────────────────────────────────────────────────
//
// The same shape the Procedures already has: one PDF per app, viewable by
// anyone in the app, replaceable by that app's admin tier.

it("offers the User Guide to an operator who cannot open Configuration", async () => {
  /* The point of putting it outside Configuration. An Inventory User has no
     `configure`, so the whole Configuration group is hidden from them — and
     they are exactly the person the guide is written for. */
  flags();
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_USER]));
  render(<AppSidebar appId="inventory" />);

  expect(await findLeaf("User Guide")).toHaveAttribute(
    "href",
    "/inventory/user-guide",
  );
  expect(group("Configuration")).not.toBeInTheDocument();
});

it("offers it to an Inventory Admin too", async () => {
  flags();
  mockUseAuth.mockReturnValue(withGroups([INVENTORY_ADMIN]));
  render(<AppSidebar appId="inventory" />);

  expect(await findLeaf("User Guide")).toBeInTheDocument();
});

it("keeps it away from somebody with no inventory rights at all", async () => {
  /* Gated by app, not by permission. Somebody holding only `products` groups
     is in the catalogue, not the warehouse. */
  flags();
  mockUseAuth.mockReturnValue(withGroups([PRODUCTS_WRITE]));
  render(<AppSidebar appId="inventory" />);

  // Their own screens are there, so the sidebar rendered — the absence below
  // is the gate doing its job rather than nothing having loaded.
  await openGroup("Products");
  expect(leaf("Product Categories")).toBeInTheDocument();
  expect(leaf("User Guide")).not.toBeInTheDocument();
});

// ── One active tab at a time ─────────────────────────────────────────────────

const current = () =>
  screen
    .getAllByRole("link")
    .filter((a) => a.getAttribute("aria-current") === "page")
    .map((a) => a.textContent);

it("lights only the page you are on, not Overview beside it", async () => {
  /* Overview is /inventory, a prefix of every inventory page, so it used to
     stay highlighted next to whichever tab was really open. */
  (usePathname as jest.Mock).mockReturnValue("/inventory/config/warehouses");
  render(<AppSidebar appId="inventory" />);

  await findLeaf("Warehouses");
  expect(current()).toEqual(["Warehouses"]);
});

it("lights the board a transfer belongs to while it is open", async () => {
  (usePathname as jest.Mock).mockReturnValue("/inventory/receipts/p1");
  render(<AppSidebar appId="inventory" />);

  await findLeaf("Receipts");
  expect(current()).toEqual(["Receipts"]);
});

it("still lights Overview on the overview itself", async () => {
  (usePathname as jest.Mock).mockReturnValue("/inventory");
  render(<AppSidebar appId="inventory" />);

  await findLeaf("Overview");
  expect(current()).toEqual(["Overview"]);
});
