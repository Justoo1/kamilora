import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TestSystemListContent } from "@/app/(dashboard)/tests/components/TestSystemListContent";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";

/**
 * QA round, the colony (2026-10-12):
 * - the list opens on Alive (Active went 2026-11-07: it said nothing about a
 *   dead animal); Archived is the archived only and All is everything;
 * - a cage movement starts where the animal is, shown and not typed, and
 *   must say where it goes.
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
        groups: [{ app_name: "test_management", permissions: ["read", "create", "update"] }],
      },
      accessToken: "t",
    },
  }),
}));

const getTestSystems = jest.fn();
const movementsCreate = jest.fn();
const movementsUpdate = jest.fn();
let mockMovements: unknown[] = [];
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getTestSystems: (q: unknown) => getTestSystems(q),
  getLocations: async () => [
    { id: "l1", name: "Cage A", is_active: true },
    { id: "l2", name: "Cage B", is_active: true },
  ],
  cageMovements: {
    list: async () => mockMovements,
    create: (...a: unknown[]) => movementsCreate(...a),
    update: (...a: unknown[]) => movementsUpdate(...a),
    remove: jest.fn(),
  },
}));
jest.mock("@/lib/hr", () => ({ getSpeciesList: async () => [] }));

beforeEach(() => {
  jest.clearAllMocks();
  mockParams = new URLSearchParams();
  mockMovements = [];
  getTestSystems.mockResolvedValue({ items: [], total: 0, page: 1, size: 25, pages: 1 });
  movementsCreate.mockResolvedValue({ id: "m1" });
  movementsUpdate.mockResolvedValue({ id: "m1" });
});

describe("the list's tabs", () => {
  it("open on Alive, in this order", async () => {
    render(<TestSystemListContent />);
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenCalledWith(
        expect.objectContaining({
          alive_only: true,
          dead_only: false,
          include_archived: false,
          archived_only: false,
        }),
      ),
    );
    // Alive, then All beside it, then the rest (Nii, 2026-11-08). "Available"
    // read like Alive again, so the free-for-a-study list says what it is.
    const tabs = ["Alive", "All", "Needs attention", "Available for study", "Deceased", "Archived"];
    for (const name of tabs) expect(screen.getByRole("button", { name })).toBeVisible();
    const shown = screen
      .getAllByRole("button")
      .map((b) => b.textContent)
      .filter((t): t is string => tabs.includes(t ?? ""));
    expect(shown).toEqual(tabs);
    expect(screen.queryByRole("button", { name: "Available" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Active" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Available for study" }));
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(
        expect.objectContaining({ available_only: true, alive_only: false, dead_only: false }),
      ),
    );
    expect(screen.queryByRole("button", { name: "Including archived" })).not.toBeInTheDocument();
  });

  it("show the archived only under Archived, and everything under All", async () => {
    render(<TestSystemListContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Archived" }));
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(
        expect.objectContaining({ archived_only: true, include_archived: false }),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(
        expect.objectContaining({ archived_only: false, include_archived: true }),
      ),
    );
  });

  it("open on the tab a link names", async () => {
    mockParams = new URLSearchParams("scope=archived");
    render(<TestSystemListContent />);
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenCalledWith(expect.objectContaining({ archived_only: true })),
    );
  });
});

async function openMovement(currentLocation: string | null) {
  render(<RecordsTab testSystemId="a1" kind="cageMovements" currentLocation={currentLocation} />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  return within(await screen.findByRole("dialog"));
}

describe("a cage movement", () => {
  it("starts where the animal is, which cannot be changed", async () => {
    const dialog = await openMovement("Cage A");
    const from = dialog.getByLabelText("Move From");
    expect(from).toHaveValue("Cage A");
    expect(from).toHaveAttribute("readonly");
  });

  it("says so when the animal has no location yet", async () => {
    const dialog = await openMovement(null);
    expect(dialog.getByLabelText("Move From")).toHaveValue("No location yet");
  });

  it("must say where it goes, and sends only that", async () => {
    const dialog = await openMovement("Cage A");
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText("Required.")).toBeVisible();
    expect(movementsCreate).not.toHaveBeenCalled();

    await dialog.findByRole("option", { name: "Cage B" });
    fireEvent.change(dialog.getByLabelText("Move To *"), { target: { value: "l2" } });
    expect(dialog.queryByText("Required.")).not.toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(movementsCreate).toHaveBeenCalled());
    const body = movementsCreate.mock.calls[0][1] as Record<string, unknown>;
    expect(body.move_to_id).toBe("l2");
    expect(body).not.toHaveProperty("move_from");
    expect(body).not.toHaveProperty("move_from_id");
  });

  it("keeps the place a saved one started from when it is edited", async () => {
    mockMovements = [
      {
        id: "m1",
        moved_on: "2026-10-01",
        move_from: { id: "l1", name: "Cage A" },
        move_to: { id: "l2", name: "Cage B" },
        reason: null,
      },
    ];
    render(<RecordsTab testSystemId="a1" kind="cageMovements" currentLocation="Cage B" />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit/ }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Move From")).toHaveValue("Cage A");
  });
});
