import { render, screen, fireEvent, waitFor } from "@/test-utils";
import GroupsPage from "@/app/(dashboard)/settings/groups/page";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/groups"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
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

import { apiClient } from "@/lib/api-client";

// 6 groups, one entry per group (each tied to a single app)
const mockApiGroups = {
  items: [
    { id: "g1", name: "Administrator",    app_name: "settings",      permissions: "read,write,create,update,delete" },
    { id: "g2", name: "Manager",          app_name: "study-radar", permissions: "read,write,create,update,delete" },
    { id: "g3", name: "QA Manager",       app_name: "compliance",    permissions: "read,write,create,update" },
    { id: "g4", name: "Researcher",       app_name: "study-radar", permissions: "read,write" },
    { id: "g5", name: "Lab Technician",   app_name: "veterinary",    permissions: "read,write,create" },
    { id: "g6", name: "Viewer",           app_name: "study-radar", permissions: "read" },
  ],
};

beforeEach(() => {
  (apiClient.get as jest.Mock).mockImplementation((url: string) => {
    if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockApiGroups);
    if (url.startsWith("/users/all")) return Promise.resolve({ items: [] });
    return Promise.resolve({});
  });
});

afterEach(() => {
  jest.clearAllMocks();
});

describe("GroupsPage", () => {
  describe("header", () => {
    it("renders the breadcrumb", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Settings")).toBeInTheDocument());
      expect(screen.getByText("Groups")).toBeInTheDocument();
    });

    it("renders the New Group button", async () => {
      render(<GroupsPage />);
      await waitFor(() =>
        expect(screen.getByRole("button", { name: /new group/i })).toBeInTheDocument()
      );
    });

    it("renders the search input", async () => {
      render(<GroupsPage />);
      await waitFor(() =>
        expect(screen.getByPlaceholderText(/search groups/i)).toBeInTheDocument()
      );
    });
  });

  describe("stats cards", () => {
    it("shows total groups count of 6", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getAllByText("6").length).toBeGreaterThanOrEqual(1));
      expect(screen.getByText("Total Groups")).toBeInTheDocument();
    });

    it("shows Total Assignments card", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Total Assignments")).toBeInTheDocument());
    });

    it("shows Built-in Groups card with count 6", async () => {
      render(<GroupsPage />);
      await waitFor(() => {
        expect(screen.getByText("Built-in Groups")).toBeInTheDocument();
        expect(screen.getAllByText("6").length).toBeGreaterThanOrEqual(1);
      });
    });
  });

  describe("group list", () => {
    it("renders all 6 groups", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const groupNames = ["Manager", "QA Manager", "Researcher", "Lab Technician", "Viewer"];
      for (const name of groupNames) {
        expect(screen.getByText(name)).toBeInTheDocument();
      }
    });

    it("marks all 6 built-in groups with a Built-in badge", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const systemBadges = screen.getAllByText("Built-in");
      expect(systemBadges).toHaveLength(6);
    });
  });

  describe("expand / collapse", () => {
    it("clicking a group card reveals its permissions", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const adminGroup = screen.getByText("Administrator");
      fireEvent.click(adminGroup.closest("div[class]")!);
      expect(screen.getByText("Module Permissions")).toBeInTheDocument();
    });

    it("clicking the same card again hides the permissions", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const adminGroup = screen.getByText("Administrator");
      const clickTarget = adminGroup.closest("div[class]")!;
      fireEvent.click(clickTarget);
      fireEvent.click(clickTarget);
      expect(screen.queryByText("Module Permissions")).not.toBeInTheDocument();
    });

    it("only one group can be expanded at a time", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const adminGroup = screen.getByText("Administrator");
      fireEvent.click(adminGroup.closest("div[class]")!);
      expect(screen.getByText("Module Permissions")).toBeInTheDocument();

      const managerGroup = screen.getByText("Manager");
      fireEvent.click(managerGroup.closest("div[class]")!);
      expect(screen.getAllByText("Module Permissions")).toHaveLength(1);
    });
  });

  describe("search", () => {
    it("filters groups by name", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const searchInput = screen.getByPlaceholderText(/search groups/i);
      fireEvent.change(searchInput, { target: { value: "QA" } });
      expect(screen.getByText("QA Manager")).toBeInTheDocument();
      expect(screen.queryByText("Administrator")).not.toBeInTheDocument();
      expect(screen.queryByText("Researcher")).not.toBeInTheDocument();
    });

    it("filters groups by description keyword", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const searchInput = screen.getByPlaceholderText(/search groups/i);
      // Description format: "Viewer — Projects (read)"
      fireEvent.change(searchInput, { target: { value: "Projects" } });
      // Groups with app_name "study-radar": Manager, Researcher, Viewer
      expect(screen.getByText("Viewer")).toBeInTheDocument();
    });

    it("shows empty state when search has no matches", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const searchInput = screen.getByPlaceholderText(/search groups/i);
      fireEvent.change(searchInput, { target: { value: "zzznomatch" } });
      expect(screen.getByText("No groups found")).toBeInTheDocument();
    });

    it("clear search button resets the filter", async () => {
      render(<GroupsPage />);
      await waitFor(() => expect(screen.getByText("Administrator")).toBeInTheDocument());
      const searchInput = screen.getByPlaceholderText(/search groups/i);
      fireEvent.change(searchInput, { target: { value: "zzznomatch" } });
      const clearButton = screen.getByRole("button", { name: /clear search/i });
      fireEvent.click(clearButton);
      expect(screen.queryByText("No groups found")).not.toBeInTheDocument();
    });
  });
});
