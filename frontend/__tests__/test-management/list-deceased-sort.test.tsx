import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TestSystemListContent } from "@/app/(dashboard)/tests/components/TestSystemListContent";

/**
 * The list after the Odoo import (Nii, 2026-11-07): most of a colony is
 * history, so the dead are found the way the living are, with a Deceased tab
 * and the date they died; any column sorts, on the server, because the list
 * is paged; and the sort is kept in the link.
 */

let mockParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  useSearchParams: () => mockParams,
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/tests/test-systems",
}));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>;
  Link.displayName = "Link";
  return Link;
});
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "test_management", permissions: ["read"] }],
      },
      accessToken: "t",
    },
  }),
}));

const getTestSystems = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getTestSystems: (q: unknown) => getTestSystems(q),
  getSpeciesPolicies: async () => [],
}));
jest.mock("@/lib/hr", () => ({ getSpeciesList: async () => [{ id: "s1", name: "Hamster" }] }));

const hamster = {
  id: "a1",
  name: "H-1",
  species: { id: "s1", name: "Hamster" },
  strain: null,
  sex: "male",
  date_of_birth: "2020-01-01",
  date_of_arrival: null,
  date_of_death: "2024-05-06",
  chip_id: null,
  is_active: true,
  status: null,
  location: null,
  weight_unit: "kilograms",
  age_years: 4,
  age_months: 4,
  current_weight_grams: null,
  body_weight_percent_change: null,
  next_due_on: null,
  next_due_label: null,
  is_alive: false,
  is_available: false,
  unavailable_reason: "Deceased",
};

beforeEach(() => {
  jest.clearAllMocks();
  mockParams = new URLSearchParams();
  window.history.replaceState(null, "", "/tests/test-systems");
  getTestSystems.mockResolvedValue({ items: [hamster], total: 1, page: 1, size: 25, pages: 1 });
});

describe("the Deceased tab", () => {
  it("asks for the dead only, and shows when they died", async () => {
    render(<TestSystemListContent />);
    const table = within(await screen.findByRole("table"));
    expect(table.queryByRole("columnheader", { name: /^Date of Death/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Deceased" }));

    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(
        expect.objectContaining({ dead_only: true, alive_only: false, include_archived: false }),
      ),
    );
    expect(await screen.findByRole("columnheader", { name: /^Date of Death/ })).toBeVisible();
    expect(window.location.search).toContain("scope=deceased");
  });
});

describe("the Arrived filter", () => {
  it("is one button with a calendar, not two date boxes", async () => {
    render(<TestSystemListContent />);
    await screen.findByRole("table");
    expect(screen.queryByLabelText("Arrived on or after")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Arrived: any date" }));
    fireEvent.click(await screen.findByRole("button", { name: "This year" }));

    const year = new Date().getFullYear();
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(
        expect.objectContaining({ arrived_from: `${year}-01-01`, page: 1 }),
      ),
    );
    expect(window.location.search).toContain(`arrived_from=${year}-01-01`);
  });
});

describe("sorting", () => {
  it("sends no sort until a heading is clicked, then that column, then the other way", async () => {
    render(<TestSystemListContent />);
    await screen.findByRole("table");
    expect(getTestSystems.mock.calls[0][0].sort).toBeUndefined();

    fireEvent.click(screen.getByRole("button", { name: /^Current Weight/ }));
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "current_weight", page: 1 }),
      ),
    );
    expect(screen.getByRole("columnheader", { name: /^Current Weight/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );

    fireEvent.click(screen.getByRole("button", { name: /^Current Weight/ }));
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "-current_weight" })),
    );
    expect(screen.getByRole("columnheader", { name: /^Current Weight/ })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
    expect(window.location.search).toContain("sort=current_weight");
    expect(window.location.search).toContain("dir=desc");
  });

  it("is read back from the link", async () => {
    mockParams = new URLSearchParams("sort=date_of_death&dir=desc&scope=deceased");
    render(<TestSystemListContent />);
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenCalledWith(
        expect.objectContaining({ sort: "-date_of_death", dead_only: true }),
      ),
    );
  });

  it("offers Availability as a plain heading: it is a reading, not a field", async () => {
    render(<TestSystemListContent />);
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: /^Availability/ })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Availability" })).toBeVisible();
  });
});
