import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import UsersPage from "@/app/(dashboard)/settings/users/page";

// One stable instance: useUrlFilters treats a new params object as "the URL
// changed" and would reset the filters a test just set.
const mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/users"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "mock-user-id", email: "admin@test.com", full_name: "Test Admin", is_admin: true, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: [] },
      accessToken: "mock-token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

jest.mock("@/context/settings-context", () => {
  // Stable references so useCallback deps don't change between renders
  const formatDate = jest.fn().mockImplementation((iso: string) => iso);
  const formatDateTime = jest.fn().mockImplementation((iso: string) => iso);
  const formatTime = jest.fn().mockImplementation((d: Date) => d.toTimeString());
  const formatShortDate = jest.fn().mockImplementation((d: Date) => d.toDateString());
  const formatNumber = jest.fn().mockImplementation((n: number) => String(n));
  const reloadSettings = jest.fn();
  const settings = { timezone: "UTC", language: "en", dateFormat: "MM/DD/YYYY", numberFormat: "comma-dot" };
  return {
    useSettings: () => ({ settings, formatDate, formatDateTime, formatTime, formatShortDate, formatNumber, reloadSettings }),
  };
});

import { apiClient } from "@/lib/api-client";

const mockApiUsers = {
  items: [
    { id: "1",  email: "admin@example.org",      active: true,  is_admin: true,  profile: { full_name: "Administrator" },          groups: [] },
    { id: "2",  email: "alf@example.org",        active: true,  is_admin: true,  profile: { full_name: "Alfred Botchway" },         groups: [] },
    { id: "3",  email: "belinda@peoplepeopleus.com",      active: true,  is_admin: false, profile: { full_name: "Belinda Waggoner" },        groups: [{ id: "g2", name: "Manager" }] },
    { id: "4",  email: "brad@example.org",       active: true,  is_admin: false, profile: { full_name: "Brad Wahle" },              groups: [{ id: "g2", name: "Manager" }] },
    { id: "5",  email: "christine@example.org",  active: true,  is_admin: false, profile: { full_name: "Christine Mejer" },         groups: [{ id: "g2", name: "Manager" }] },
    { id: "6",  email: "greg@example.org",       active: true,  is_admin: false, profile: { full_name: "Gregory Bricker" },         groups: [{ id: "g2", name: "Manager" }] },
    { id: "7",  email: "dsmith@consultant.example",          active: true,  is_admin: false, profile: { full_name: "Deena Smith" },             groups: [{ id: "g3", name: "QA Manager" }] },
    { id: "8",  email: "karen@example.org",      active: true,  is_admin: false, profile: { full_name: "Karen Mitchell" },          groups: [{ id: "g3", name: "QA Manager" }] },
    { id: "9",  email: "austin@example.org",     active: true,  is_admin: false, profile: { full_name: "Austin Pinkston" },         groups: [{ id: "g4", name: "Researcher" }] },
    { id: "10", email: "celena@example.org",     active: true,  is_admin: false, profile: { full_name: "Celena Lee" },              groups: [{ id: "g4", name: "Researcher" }] },
    { id: "11", email: "brycev@example.org",     active: true,  is_admin: false, profile: { full_name: "Bryce Visnick" },           groups: [{ id: "g4", name: "Researcher" }] },
    { id: "12", email: "elena@example.org",      active: true,  is_admin: false, profile: { full_name: "Elena Lawson" },            groups: [{ id: "g4", name: "Researcher" }] },
    { id: "13", email: "cm2@example.org",        active: true,  is_admin: false, profile: { full_name: "Christine Mejer" },         groups: [{ id: "g4", name: "Researcher" }] },
    { id: "14", email: "dharma@example.org",     active: true,  is_admin: false, profile: { full_name: "Dharmalingam Subramaniam" },groups: [{ id: "g4", name: "Researcher" }] },
    { id: "15", email: "nathan@example.org",     active: true,  is_admin: false, profile: { full_name: "Nathan Price" },            groups: [{ id: "g4", name: "Researcher" }] },
    { id: "16", email: "daniell@example.org",    active: true,  is_admin: false, profile: { full_name: "Daniel Lang" },             groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "17", email: "abigail@example.org",    active: true,  is_admin: false, profile: { full_name: "Abigail Stone" },           groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "18", email: "christiana@example.org", active: true,  is_admin: false, profile: { full_name: "Christiana Farmer" },       groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "19", email: "christopher@example.org",active: true,  is_admin: false, profile: { full_name: "Christopher Lopez" },       groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "20", email: "dylan@example.org",      active: true,  is_admin: false, profile: { full_name: "Dylan Hawkins" },           groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "21", email: "heather@example.org",    active: true,  is_admin: false, profile: { full_name: "Heather Goodliff" },        groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "22", email: "marcus@example.org",     active: true,  is_admin: false, profile: { full_name: "Marcus Webb" },             groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "23", email: "kevin@example.org",      active: false, is_admin: false, is_locked: true, profile: { full_name: "Kevin Larson" }, groups: [{ id: "g4", name: "Researcher" }] },
    { id: "24", email: "laura@example.org",      active: true,  is_admin: false, profile: { full_name: "Laura Chen" },              groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "25", email: "olivia@example.org",     active: true,  is_admin: false, profile: { full_name: "Olivia Grant" },            groups: [{ id: "g5", name: "Lab Technician" }] },
    { id: "26", email: "hai@example.org",        active: true,  is_admin: true,  profile: { full_name: "Hai Hilvitz" },             groups: [] },
    { id: "27", email: "dwight@example.org",     active: true,  is_admin: false, profile: { full_name: "Dwight Anderson" },         groups: [{ id: "g2", name: "Manager" }] },
    { id: "28", email: "jessica@peoplepeopleus.com",      active: false, is_admin: false, profile: { full_name: "Jessica Thomas" },          groups: [{ id: "g6", name: "Viewer" }] },
  ],
};

// Groups matching the mock users so the dropdown filter is populated
const mockGroups = {
  items: [
    { id: "g1", name: "Administrator",  app_name: "users", permissions: [] },
    { id: "g2", name: "Manager",        app_name: "users", permissions: [] },
    { id: "g3", name: "QA Manager",     app_name: "users", permissions: [] },
    { id: "g4", name: "Researcher",     app_name: "users", permissions: [] },
    { id: "g5", name: "Lab Technician", app_name: "users", permissions: [] },
    { id: "g6", name: "Viewer",         app_name: "users", permissions: [] },
  ],
};

/** Wait for the users to finish loading by checking the Total Users stat card
 *  (26 — the two inactive users, 23 and 28, are hidden by default). */
async function waitForLoad() {
  await waitFor(() => expect(statCardValue("Total Users")).toBe("26"));
}

/** The number shown on a stat card (its value sits just above its label). */
function statCardValue(label: string): string | null | undefined {
  return screen.queryByText(label, { selector: "p" })?.previousElementSibling?.textContent;
}

/** One of the Active / Inactive / All account-status toggle buttons. */
function statusButton(label: "Active" | "Inactive" | "All"): HTMLElement {
  const match = screen
    .getAllByRole("button", { name: new RegExp(`^${label}\\b`) })
    .find((b) => b.hasAttribute("aria-pressed"));
  if (!match) throw new Error(`No ${label} status button`);
  return match;
}

/** User names in table order. */
function rowNames(): string[] {
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((r) => r.querySelector("td p")?.textContent ?? "");
}

beforeEach(() => {
  (apiClient.get as jest.Mock).mockImplementation((url: string) => {
    if (url.startsWith("/users/all")) return Promise.resolve(mockApiUsers);
    if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockGroups);
    return Promise.resolve({});
  });
});

afterEach(() => {
  jest.clearAllMocks();
});

describe("UsersPage", () => {
  describe("header", () => {
    it("renders the breadcrumb", async () => {
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Settings")).toBeInTheDocument());
      expect(screen.getAllByText("Users").length).toBeGreaterThan(0);
    });

    it("renders the Create User button", async () => {
      render(<UsersPage />);
      await waitFor(() =>
        expect(screen.getByRole("button", { name: /create user/i })).toBeInTheDocument()
      );
    });
  });

  describe("stats cards", () => {
    it("shows Total Users card counting the active users shown by default", async () => {
      render(<UsersPage />);
      await waitForLoad();
      expect(statCardValue("Total Users")).toBe("26");
    });

    it("recalculates every card from the search results", async () => {
      render(<UsersPage />);
      await waitForLoad();
      expect(statCardValue("Administrators")).toBe("3");

      fireEvent.change(screen.getByPlaceholderText(/search users/i), { target: { value: "Alfred" } });

      expect(statCardValue("Total Users")).toBe("1");
      expect(statCardValue("Active")).toBe("1");
      expect(statCardValue("Administrators")).toBe("1");
    });

    it("recalculates the cards for the group and status filters", async () => {
      render(<UsersPage />);
      await waitForLoad();

      fireEvent.click(statusButton("All"));
      expect(statCardValue("Total Users")).toBe("28");

      fireEvent.click(statusButton("Inactive"));
      expect(statCardValue("Total Users")).toBe("2");
      expect(statCardValue("Active")).toBe("0");
      expect(statCardValue("Administrators")).toBe("0");
    });

    it("shows Administrators stat card", async () => {
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Administrators")).toBeInTheDocument());
    });

    it("shows New This Month stat card", async () => {
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("New This Month")).toBeInTheDocument());
    });

    it("shows Active stat card label", async () => {
      render(<UsersPage />);
      await waitFor(() =>
        expect(screen.getAllByText("Active").length).toBeGreaterThanOrEqual(1)
      );
    });
  });

  describe("group filter", () => {
    it("renders the All button and Group dropdown", async () => {
      render(<UsersPage />);
      await waitForLoad();

      // "All" pill should be present
      const allButton = screen.getAllByRole("button").find(
        (b) => b.textContent?.trim().startsWith("All")
      );
      expect(allButton).toBeDefined();

      // "Group" dropdown trigger should be present
      const groupButton = screen.getAllByRole("button").find(
        (b) => b.textContent?.trim().startsWith("Group")
      );
      expect(groupButton).toBeDefined();
    });

    it("shows group names with member counts inside the dropdown", async () => {
      render(<UsersPage />);
      await waitForLoad();

      // Open the Group dropdown
      const groupButton = screen.getAllByRole("button").find(
        (b) => b.textContent?.trim().startsWith("Group")
      )!;
      fireEvent.click(groupButton);

      // Each group appears as a dropdown button containing the group name + member count.
      // We use compound button queries (name + count) to avoid false matches from
      // the role column in the user table, which also renders group names as text.
      await waitFor(() => {
        const buttons = screen.getAllByRole("button");
        // Manager: 5 members (users 3,4,5,6,27)
        const managerBtn = buttons.find(
          (b) => b.textContent?.includes("Manager") && b.textContent?.includes("5")
        );
        expect(managerBtn).toBeDefined();
      });

      const buttons = screen.getAllByRole("button");
      // QA Manager: 2 members
      expect(buttons.find((b) => b.textContent?.includes("QA Manager") && b.textContent?.includes("2"))).toBeDefined();
      // Researcher: 7 active members (users 9-15; 23 is inactive and hidden by default)
      expect(buttons.find((b) => b.textContent?.includes("Researcher") && b.textContent?.includes("7"))).toBeDefined();
      // Lab Technician: 9 members (users 16-22, 24, 25)
      expect(buttons.find((b) => b.textContent?.includes("Lab Technician") && b.textContent?.includes("9"))).toBeDefined();
      // Viewer: 0 active members (its one member, user 28, is inactive)
      expect(buttons.find((b) => b.textContent?.includes("Viewer") && b.textContent?.includes("0"))).toBeDefined();
      // Administrator: 0 members — users 1, 2, 26 are admins via is_admin, not via an
      // actual "Administrator" group membership (their groups arrays are empty), and
      // counts here now reflect real group membership rather than the display label.
      expect(buttons.find((b) => b.textContent?.includes("Administrator") && b.textContent?.includes("0"))).toBeDefined();
    });
  });

  describe("search", () => {
    it("filters users by name", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const searchInput = screen.getByPlaceholderText(/search users/i);
      fireEvent.change(searchInput, { target: { value: "Alfred" } });
      expect(screen.getByText("Alfred Botchway")).toBeInTheDocument();
      expect(screen.getByText("1 / 28")).toBeInTheDocument();
    });

    it("filters users by email", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const searchInput = screen.getByPlaceholderText(/search users/i);
      fireEvent.change(searchInput, { target: { value: "dsmith@consultant.example" } });
      expect(screen.getByText("Deena Smith")).toBeInTheDocument();
    });

    it("shows empty state when search has no matches", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const searchInput = screen.getByPlaceholderText(/search users/i);
      fireEvent.change(searchInput, { target: { value: "zzznomatch999" } });
      expect(screen.getByText("No users found")).toBeInTheDocument();
      expect(screen.getByText(/try a different search, role or status filter/i)).toBeInTheDocument();
    });

    it("clear filters button resets search", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const searchInput = screen.getByPlaceholderText(/search users/i);
      fireEvent.change(searchInput, { target: { value: "zzznomatch999" } });
      const clearButton = screen.getByRole("button", { name: /clear filters/i });
      fireEvent.click(clearButton);
      expect(screen.queryByText("No users found")).not.toBeInTheDocument();
    });
  });

  describe("user status badges", () => {
    it("shows Locked badge for a user with is_locked: true", async () => {
      render(<UsersPage />);
      await waitForLoad();
      // Kevin Larson (id 23) has is_locked: true (and is inactive, so ask for those)
      fireEvent.click(statusButton("Inactive"));
      expect(screen.getByText("Locked")).toBeInTheDocument();
    });

    it("shows Pending badge for a user with active: false and email_verified absent/false", async () => {
      render(<UsersPage />);
      await waitForLoad();
      // Jessica Thomas (id 28) has active: false and no email_verified field (defaults to false)
      fireEvent.click(statusButton("Inactive"));
      expect(screen.getByText("Pending")).toBeInTheDocument();
    });

    it("shows Unverified badge for a user with active: true and email_verified: false", async () => {
      (apiClient.get as jest.Mock).mockImplementation((url: string) => {
        if (url.startsWith("/users/all")) {
          return Promise.resolve({
            items: [
              {
                id: "99",
                email: "unverified@example.com",
                active: true,
                is_admin: false,
                email_verified: false,
                profile: { full_name: "Unverified User" },
                groups: [],
              },
            ],
          });
        }
        if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockGroups);
        return Promise.resolve({});
      });

      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Unverified User")).toBeInTheDocument());
      expect(screen.getByText("Unverified")).toBeInTheDocument();
    });

    it("does not show any badge for a fully active and verified user", async () => {
      (apiClient.get as jest.Mock).mockImplementation((url: string) => {
        if (url.startsWith("/users/all")) {
          return Promise.resolve({
            items: [
              {
                id: "100",
                email: "active@example.com",
                active: true,
                is_admin: false,
                email_verified: true,
                is_locked: false,
                profile: { full_name: "Active User" },
                groups: [],
              },
            ],
          });
        }
        if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockGroups);
        return Promise.resolve({});
      });

      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Active User")).toBeInTheDocument());
      expect(screen.queryByText("Locked")).not.toBeInTheDocument();
      expect(screen.queryByText("Pending")).not.toBeInTheDocument();
      expect(screen.queryByText("Unverified")).not.toBeInTheDocument();
    });

    it("shows Unlock Account option in actions menu for a locked user", async () => {
      (apiClient.get as jest.Mock).mockImplementation((url: string) => {
        if (url.startsWith("/users/all")) {
          return Promise.resolve({
            items: [
              {
                id: "55",
                email: "locked@example.com",
                active: false,
                is_admin: false,
                is_locked: true,
                email_verified: false,
                profile: { full_name: "Locked User" },
                groups: [],
              },
            ],
          });
        }
        if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockGroups);
        return Promise.resolve({});
      });
      (apiClient.post as jest.Mock).mockResolvedValueOnce({});

      render(<UsersPage />);
      await waitFor(() => expect(statusButton("Inactive")).toBeInTheDocument());
      fireEvent.click(statusButton("Inactive"));
      expect(screen.getByText("Locked User")).toBeInTheDocument();

      // Open the single More actions menu
      const moreButton = screen.getByTitle("More actions");
      fireEvent.click(moreButton);

      await waitFor(() =>
        expect(screen.getByText(/unlock account/i)).toBeInTheDocument()
      );
      fireEvent.click(screen.getByText(/unlock account/i));

      await waitFor(() =>
        expect(apiClient.post).toHaveBeenCalledWith("/users/unlock/55", {})
      );
    });
  });

  describe("status filter", () => {
    it("shows only active users by default", async () => {
      render(<UsersPage />);
      await waitForLoad();
      expect(statusButton("Active")).toHaveAttribute("aria-pressed", "true");
      expect(screen.getByText("Belinda Waggoner")).toBeInTheDocument();
      expect(screen.queryByText("Kevin Larson")).not.toBeInTheDocument();
      expect(screen.queryByText("Jessica Thomas")).not.toBeInTheDocument();
    });

    it("shows only inactive users under Inactive, and both under All", async () => {
      render(<UsersPage />);
      await waitForLoad();

      fireEvent.click(statusButton("Inactive"));
      expect(screen.getByText("Kevin Larson")).toBeInTheDocument();
      expect(screen.getByText("Jessica Thomas")).toBeInTheDocument();
      expect(screen.queryByText("Belinda Waggoner")).not.toBeInTheDocument();

      fireEvent.click(statusButton("All"));
      expect(screen.getByText("Kevin Larson")).toBeInTheDocument();
      expect(screen.getByText("Belinda Waggoner")).toBeInTheDocument();
    });

    it("labels each status with how many users it holds", async () => {
      render(<UsersPage />);
      await waitForLoad();
      expect(statusButton("Active")).toHaveTextContent("26");
      expect(statusButton("Inactive")).toHaveTextContent("2");
      expect(statusButton("All")).toHaveTextContent("28");
    });
  });

  describe("column sorting", () => {
    it("sorts by a heading ascending, then descending on the second click", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const userHeading = screen.getByRole("button", { name: /^user/i });

      fireEvent.click(userHeading);
      expect(rowNames()[0]).toBe("Abigail Stone");
      expect(screen.getByRole("columnheader", { name: /user/i })).toHaveAttribute("aria-sort", "ascending");

      fireEvent.click(userHeading);
      expect(rowNames()[0]).toBe("Olivia Grant");
      expect(screen.getByRole("columnheader", { name: /user/i })).toHaveAttribute("aria-sort", "descending");
    });

    it("sorts by email", async () => {
      render(<UsersPage />);
      await waitForLoad();
      fireEvent.click(screen.getByRole("button", { name: /^email/i }));
      const names = rowNames();
      expect(names[0]).toBe("Abigail Stone"); // abigail@…
      expect(names[names.length - 1]).toBe("Olivia Grant"); // olivia@… sorts last
    });

    it("sorts Last Active by the real login time, never-logged-in users last", async () => {
      (apiClient.get as jest.Mock).mockImplementation((url: string) => {
        if (url.startsWith("/users/all")) {
          return Promise.resolve({
            items: [
              { id: "a", email: "a@example.com", active: true, is_admin: false, last_login: null, profile: { full_name: "Never In" }, groups: [] },
              { id: "b", email: "b@example.com", active: true, is_admin: false, last_login: "2026-01-02T00:00:00Z", profile: { full_name: "Older Login" }, groups: [] },
              { id: "c", email: "c@example.com", active: true, is_admin: false, last_login: "2026-03-04T00:00:00Z", profile: { full_name: "Newer Login" }, groups: [] },
            ],
          });
        }
        if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockGroups);
        return Promise.resolve({});
      });
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Never In")).toBeInTheDocument());
      const heading = screen.getByRole("button", { name: /^last active/i });

      fireEvent.click(heading);
      expect(rowNames()).toEqual(["Older Login", "Newer Login", "Never In"]);
      fireEvent.click(heading);
      expect(rowNames()).toEqual(["Newer Login", "Older Login", "Never In"]);
    });
  });

  describe("forget trusted browsers (admin)", () => {
    it("confirms, then makes every browser of that user ask for a code", async () => {
      (apiClient.delete as jest.Mock).mockResolvedValueOnce(null);
      render(<UsersPage />);
      await waitForLoad();

      const row = screen.getByText("Belinda Waggoner").closest("tr") as HTMLElement;
      fireEvent.click(within(row).getByTitle("More actions"));
      fireEvent.click(await screen.findByText(/forget trusted browsers/i));

      expect(apiClient.delete).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: /forget browsers/i }));

      await waitFor(() =>
        expect(apiClient.delete).toHaveBeenCalledWith("/auth/trusted-devices/users/3"),
      );
    });
  });

  describe("view toggle", () => {
    it("defaults to list view (shows table headers)", async () => {
      render(<UsersPage />);
      await waitForLoad();
      expect(screen.getByText("Email")).toBeInTheDocument();
      expect(screen.getByText("Role")).toBeInTheDocument();
      expect(screen.getByText("Status")).toBeInTheDocument();
      expect(screen.getByText("Last Active")).toBeInTheDocument();
    });

    it("switches to grid view when grid button is clicked", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const gridButton = screen.getByTitle("Grid view");
      fireEvent.click(gridButton);
      expect(screen.queryByText("Last Active")).not.toBeInTheDocument();
    });

    it("switches back to list view", async () => {
      render(<UsersPage />);
      await waitForLoad();
      const gridButton = screen.getByTitle("Grid view");
      fireEvent.click(gridButton);
      const listButton = screen.getByTitle("List view");
      fireEvent.click(listButton);
      expect(screen.getByText("Last Active")).toBeInTheDocument();
    });
  });

  describe("role column — derived from real group names", () => {
    const groupAdminItem = { id: "g-emp-admin", name: "Employee Admin", app_name: "hr_employees", permissions: [] };
    const groupAcctItem = { id: "g-acct-mgr", name: "Accounting Manager", app_name: "accounting", permissions: [] };

    function mockUsersAndGroups(items: unknown[]) {
      (apiClient.get as jest.Mock).mockImplementation((url: string) => {
        if (url.startsWith("/users/all")) return Promise.resolve({ items });
        if (url.startsWith("/security_groups/groups")) {
          return Promise.resolve({ items: [groupAdminItem, groupAcctItem] });
        }
        return Promise.resolve({});
      });
    }

    it("shows the real group name instead of falling back to Viewer", async () => {
      mockUsersAndGroups([
        { id: "201", email: "empadmin@example.com", active: true, is_admin: false, email_verified: true, profile: { full_name: "Emma Admin" }, groups: [{ id: "g-emp-admin", name: "Employee Admin" }] },
      ]);
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Emma Admin")).toBeInTheDocument());
      expect(screen.getByText("Employee Admin")).toBeInTheDocument();
      expect(screen.queryByText("Viewer")).not.toBeInTheDocument();
    });

    it("joins multiple group names for a user with more than one group", async () => {
      mockUsersAndGroups([
        { id: "202", email: "multi@example.com", active: true, is_admin: false, email_verified: true, profile: { full_name: "Multi Role" }, groups: [{ id: "g-acct-mgr", name: "Accounting Manager" }, { id: "g-emp-admin", name: "Employee Admin" }] },
      ]);
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Multi Role")).toBeInTheDocument());
      expect(screen.getByText("Accounting Manager, Employee Admin")).toBeInTheDocument();
    });

    it("shows 'No role assigned' for a non-admin user with zero groups", async () => {
      mockUsersAndGroups([
        { id: "203", email: "norole@example.com", active: true, is_admin: false, email_verified: true, profile: { full_name: "No Role Person" }, groups: [] },
      ]);
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("No Role Person")).toBeInTheDocument());
      expect(screen.getByText("No role assigned")).toBeInTheDocument();
      expect(screen.queryByText("Viewer")).not.toBeInTheDocument();
    });

    it("still shows Administrator for an admin, ignoring group membership", async () => {
      mockUsersAndGroups([
        { id: "204", email: "admin2@example.com", active: true, is_admin: true, email_verified: true, profile: { full_name: "Admin Two" }, groups: [{ id: "g-emp-admin", name: "Employee Admin" }] },
      ]);
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Admin Two")).toBeInTheDocument());
      expect(screen.getByText("Administrator")).toBeInTheDocument();
    });

    it("filtering by a group still includes a multi-group member", async () => {
      mockUsersAndGroups([
        { id: "205", email: "multi2@example.com", active: true, is_admin: false, email_verified: true, profile: { full_name: "Multi Two" }, groups: [{ id: "g-acct-mgr", name: "Accounting Manager" }, { id: "g-emp-admin", name: "Employee Admin" }] },
        { id: "206", email: "single@example.com", active: true, is_admin: false, email_verified: true, profile: { full_name: "Single Role" }, groups: [{ id: "g-emp-admin", name: "Employee Admin" }] },
      ]);
      render(<UsersPage />);
      await waitFor(() => expect(screen.getByText("Multi Two")).toBeInTheDocument());

      const groupButton = screen.getAllByRole("button").find(
        (b) => b.textContent?.trim().startsWith("Group")
      )!;
      fireEvent.click(groupButton);
      await waitFor(() => expect(screen.getByText("Accounting Manager")).toBeInTheDocument());
      fireEvent.click(screen.getByText("Accounting Manager"));

      expect(screen.getByText("Multi Two")).toBeInTheDocument();
      expect(screen.queryByText("Single Role")).not.toBeInTheDocument();
    });
  });
});
