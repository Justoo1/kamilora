import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ConfigurationContent } from "@/app/(dashboard)/tests/components/ConfigurationContent";
import { NAV_CONFIGS } from "@/lib/nav-configs";

/**
 * The module's catalogues on one page, as cards.
 *
 * Odoo had no screens for these at all. Six sidebar entries for six short
 * lists made the module look bigger than it is; one page, one card each.
 */

jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});
jest.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: jest.fn() }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "test_management", permissions: ["read", "create", "update", "configure"] }],
      },
      accessToken: "t",
    },
  }),
}));
jest.mock("@/lib/hr", () => ({ getSpeciesList: jest.fn(async () => []) }));
jest.mock("@/lib/products", () => ({
  ...jest.requireActual("@/lib/products"),
  fetchProductTemplates: jest.fn(async () => ({ items: [], total: 0, page: 1, size: 200 })),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getSpeciesPolicies: jest.fn(async () => []),
  getLocations: jest.fn(async () => [
    { id: "l1", name: "Cage 143-1", notes: null, is_active: true, room_id: null },
  ]),
  updateLocation: jest.fn(async (id: string, body: object) => ({ id, ...body })),
  getColonyStatuses: jest.fn(async () => []),
  getStrains: jest.fn(async () => []),
  getProcedureTypes: jest.fn(async () => []),
  getVaccines: jest.fn(async () => []),
}));

const CARDS = [
  "Species Policies",
  "Locations",
  "Colony Statuses",
  "Strains",
  "Procedure Types",
  "Vaccines",
  "Test System Products",
];

beforeEach(() => {
  window.history.replaceState(null, "", "/tests/config");
});

it("offers every catalogue as a tab, in one order, one in view at a time", async () => {
  render(<ConfigurationContent />);
  await screen.findByRole("heading", { name: "Configuration" });
  expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual(CARDS);
  // Seven cards stacked on one page was a long scroll; one shows at a time.
  expect(screen.getByRole("tablist", { name: "Catalogues" })).toHaveAttribute("aria-orientation", "vertical");
  expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Species Policies"]);
});

it("switches catalogue on click, and each one can add a row from the page", async () => {
  render(<ConfigurationContent />);
  fireEvent.click(await screen.findByRole("tab", { name: "Locations" }));
  const panel = screen.getByRole("tabpanel");
  expect(within(panel).getByRole("heading", { name: "Locations" })).toBeVisible();
  // The add row appears on request, so the list is what the page opens on.
  fireEvent.click(within(panel).getByRole("button", { name: "Add location" }));
  expect(within(panel).getByLabelText(/Location name/)).toBeVisible();
  expect(window.location.hash).toBe("#locations");
});

it("edits a row in place, with no status column and no deactivate", async () => {
  const { updateLocation } = jest.requireMock("@/lib/test-management");
  render(<ConfigurationContent />);
  fireEvent.click(await screen.findByRole("tab", { name: "Locations" }));
  const panel = screen.getByRole("tabpanel");
  await within(panel).findByText("Cage 143-1");
  expect(within(panel).queryByText(/^Status$|Active|Deactivate|Reactivate/)).not.toBeInTheDocument();

  fireEvent.click(within(panel).getByRole("button", { name: "Edit Cage 143-1" }));
  fireEvent.change(within(panel).getByLabelText("Location name"), { target: { value: "Cage 143-2" } });
  fireEvent.click(within(panel).getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(updateLocation).toHaveBeenCalledWith("l1", { name: "Cage 143-2", notes: null }),
  );
});

it("opens the catalogue named in the address, so the old per-catalogue links still land", async () => {
  window.history.replaceState(null, "", "/tests/config#strains");
  render(<ConfigurationContent />);
  expect(await screen.findByRole("heading", { name: "Strains" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "Strains" })).toHaveAttribute("aria-selected", "true");
});

it("is one sidebar entry, not six", () => {
  const nav = NAV_CONFIGS["test-management"].nav;
  const entry = nav.find((e) => e.label === "Configuration");
  expect(entry).toBeDefined();
  expect(entry!.type).toBe("link");
  expect((entry as { href: string }).href).toBe("/tests/config");
  expect((entry as { requiredPermissions?: string[] }).requiredPermissions).toEqual(["configure"]);
});
